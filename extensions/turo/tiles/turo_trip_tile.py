from dataclasses import dataclass
from datetime import datetime, timedelta
from dateutil.relativedelta import relativedelta

from munch import DefaultMunch
import math
from glslib.glsdb import GLSDb
from pymirror.pmtile import PMTile
from tables.turo_trips_table import TuroTripsTable
from tables.turo_vehicles_table import TuroVehiclesTable

from tiles.turo_calculations import annual_income, annual_sum_of_days

BAR_COLORS = {
    "Booked": "orange",
    "In-progress": "blue",
    "Completed": "green",
    "Personal": "gray",
    "Blocked": "red",
    "Dummy": None
}
STATUS_LIST = BAR_COLORS.keys()

@dataclass
class TuroTripConfig:
    database_url: str 
    vehicle_nickname: str 
    refresh_time: str = "60s"
    nmonths: int = 3
    start_date: str = None
    hide_months: bool = False
    hide_vehicle_name: bool = False
    day_marker_color: str = "#444"

class TuroTripTile(PMTile):
    def __init__(self, pm, config: DefaultMunch):
        super().__init__(pm, config)
        self._trip: TuroTripConfig = pm.configurator.from_dict(config.turo_trip, TuroTripConfig)
        self.timer.set_timeout(self._trip.refresh_time)
        self.turo_db = GLSDb(self._trip.database_url)
        self.dims = self._compute_dimensions(32)
        self.nmonths = self._trip.nmonths
        self.cal = self._compute_cal_values()

    def _compute_cal_values(self):
        cal = DefaultMunch()
        if self._trip.start_date:
            cal.start = datetime.strptime(self._trip.start_date, "%Y-%m-%d")
        else:
            cal.start = datetime.now()
        # set time to 0:00:00
        cal.start = cal.start.replace(hour=0, minute=0, second=0, microsecond=0)
        cal.start = cal.start.replace(day=1) # start at the beginning of the month
        cal.start = cal.start - relativedelta(months=self.nmonths // 2) # center the months around the current month
        cal.start = cal.start.replace(day=1) # start at the beginning of the month, again
        cal.end = cal.start + relativedelta(months=self.nmonths) - timedelta(days=1)
        cal.days = (cal.end - cal.start).days + 1
        cal.pixels_per_day = self.bitmap.width / cal.days
        return cal
    
    def _compute_dimensions(self, title_font_size: int = 32):
        dims = DefaultMunch()
        dims.padding = 4
        dims.title_font_size = title_font_size
        dims.month_font_size = 16
        dims.earnings_font_size = 12
        dims.stats_font_size = 10
        dims.trip_box_font_size = 10
        dims.trip_box_h = dims.trip_box_font_size + dims.padding * 2
        dims.month_h = \
            dims.padding + dims.month_font_size + \
            dims.padding + dims.earnings_font_size + \
            dims.padding + dims.trip_box_h
        return dims

    def _compute_month_box(self, month_n, x, y, w, h):
        cal = self.cal
        box = DefaultMunch()
        box.start = cal.start + relativedelta(months=month_n)
        box.end = box.start + relativedelta(months=1) - relativedelta(days=1)
        box.days = (box.end - box.start).days + 1
        box.pixels_per_day = self.cal.pixels_per_day
        box.x = int(x + round((box.start - cal.start).days * cal.pixels_per_day))
        box.y = y
        box.w = int(box.days * cal.pixels_per_day)
        box.h = h
        return box
    
    def _compute_trip_bar(self, y, month, trip_start=None, trip_end=None, trip_days=None):
        bar = DefaultMunch()
        bar.x = 0
        bar.y = y
        bar.h = self.dims.trip_box_h
        bar.colors = BAR_COLORS
        if trip_start and trip_end:
            bar.start_days = (trip_start - self.cal.start).total_seconds() / 86400
            bar.end_days = (trip_end - self.cal.start).total_seconds() / 86400
            bar.days = bar.end_days - bar.start_days
            bar.x += round(bar.start_days * month.pixels_per_day)
            bar.w = round(bar.days * month.pixels_per_day) - 1
            if bar.w < 1: bar.w = 0
        return bar
        
    def _render_today_marker(self, x, y, vehicle, vehicle_trips):
        today = datetime.now()
        bm, gfx = self._gfx_push()
        w, h = bm.width, self.dims.month_h
        for month_n in range(0, self.nmonths):
            marker_date = self.cal.start + relativedelta(months=month_n)
            if marker_date.month == today.month:
               box = self._compute_month_box(month_n, x, y, w, h)
               marker_w = 3
               # marker_x = box.x + box.pixels_per_day * (today.day - 1) + box.pixels_per_day * 0.5 - marker_w / 2
               marker_x = box.x + box.pixels_per_day * (today - marker_date).total_seconds() / 86400 - marker_w / 2
               x, y = bm.rectangle((marker_x, box.y+self.dims.padding, marker_x + marker_w, box.y+box.h+self.dims.padding), "white", "red")
        self._gfx_pop()
        return x, y

    def _render_midnight_markers(self, box):
        color = self._trip.day_marker_color
        bm, gfx = self._gfx_push()
        gfx.fill_color = color
        gfx.color = color
        for day in range((box.end - box.start).days + 2):
            x = box.x + round(day * box.pixels_per_day)
            y = box.y
            h = box.h
            _x, _y = bm.rectangle((x, y, x + 1, y + h), fill=color, outline=None)
        self._gfx_pop()
        return _x, _y

    def _render_weekend_markers(self, box):
        bm, gfx = self._gfx_push()
        gfx.fill_color = "#333"
        gfx.color = "#333"
        for day in range((box.end - box.start).days + 1):
            trip_day = box.start + timedelta(days=day)
            if trip_day.weekday() >= 5: # Saturday or Sunday
                x = box.x + round(day * box.pixels_per_day)
                y = box.y
                w = round(box.pixels_per_day)
                h = box.h
                _x, _y = bm.rectangle((x, y, x+w, y+h), fill="#333", outline=None)
        self._gfx_pop()
        return _x, _y

    def _render_trip_days_bar(self, gfx, y, bar, the_trip):
        y += self.dims.padding
        gfx.set_font(None, self.dims.trip_box_font_size)
        bar_rect = (bar.x, y, bar.x + bar.w, y + bar.h)
        self.bitmap.rectangle(bar_rect, fill=bar.colors[the_trip.trip_status])
        x, y = self.bitmap.text_box(bar_rect, f"{the_trip.trip_days}d")
        # print(f"... {the_trip.total_earnings} {the_trip.trip_days}")
        if the_trip.total_earnings and the_trip.trip_days:
            earnings_per_day = round(the_trip.total_earnings / the_trip.trip_days)
            new_rect = (bar.x, y+self.dims.padding, bar.x + bar.w, y + +self.dims.padding + bar.h)
            # print(f"... ... {new_rect} {earnings_per_day}")
            self.bitmap.text_box(new_rect, f"${earnings_per_day}")
        return x, y

    def _render_trip_earnings(self, gfx, y, box, bar, trip):
        gfx.set_font(None, self.dims.earnings_font_size)
        y += self.dims.padding * 2
        earnings = "\u2800" # Braille Pattern Blank
        if trip.total_earnings is not None:
            earnings = f"${round(trip.total_earnings)}"
            x, y = self.bitmap.text_box((bar.x, y, bar.x + bar.w, y + bar.h - 1), earnings)
        else:
            distance_traveled = f"{trip.distance_traveled}"
            _y = y + bar.h * 2
            x, y = self.bitmap.text_box((bar.x, y, bar.x + bar.w, y + bar.h - 1), " ")
            if trip.distance_traveled is not None:
                x, _y = self.bitmap.text_box((bar.x, _y, bar.x + bar.w, _y + bar.h - 1), distance_traveled)
        return x, y

    def _render_trip(self, x, y, month_n, vehicle, vehicle_trips, status_list):
        bm, gfx = self._gfx_push()
        w, h = bm.width, self.dims.month_h
        box = self._compute_month_box(month_n, x, y, w, h)
        bar = self._compute_trip_bar(y, box, box.start, box.end)
        _x, _y = (x, y)
        for trip in vehicle_trips:
            trip_start = trip.trip_start
            trip_end = trip.trip_end
            if trip.trip_status not in (status_list): 
                print("...Skipping trip ", trip.trip_status)
                continue # its not an interesting trip
            if trip_end <= trip_start: continue # might happen if we use the min/max values
            # if (trip_start > box.end): continue # if the trip is not within the month boundary
            # if (trip_end < box.start): continue # if the trip is not within the month boundary
            # if trip.trip_status == "Blocked":
            #     print("Blocked trip: ", trip.vehicle_nickname, trip.trip_status, trip_start, trip_end, box.start, box.end)
            bar = self._compute_trip_bar(y, box, trip_start, trip_end, trip.trip_days)
            if trip.trip_status in ("Personal", "Blocked"):
                trip.total_earnings = None # we dont want to show earnings for personal trips
            _x, y0 = self._render_trip_earnings(gfx, y, box, bar, trip)
            _x, _y = self._render_trip_days_bar(gfx, y0, bar, trip)
        bar.y += self.dims.padding
        self._gfx_pop()
        return _x, _y

    def _render_trips(self, x, y, vehicle, vehicle_trips, status_list):
        _x, _y = (0, 0)
        for month_n in range(0, self.nmonths):
            _x, _y = self._render_trip(x, y, month_n, vehicle, vehicle_trips, status_list)
        return _x, _y

    def _render_vehicle_name(self, x, y, vehicle_name, vehicle_trips):
        if self._trip.hide_vehicle_name:
            return x, y
        gfx = self.bitmap.gfx_push()
        booked_income = round(annual_income(vehicle_trips, ["Booked", "In-progress"]))
        completed_income = round(annual_income(vehicle_trips, ["Completed"]))
        days = annual_sum_of_days(vehicle_trips, ["Booked", "In-progress", "Completed"])
        total_income = booked_income + completed_income
        average_income = round(total_income / days, 2) if days > 0 else 0
        vehicle_name = f"{vehicle_name} - ${str(completed_income)} (${str(booked_income)}) => ${str(total_income)} ({str(days)}d * ${str(average_income)}/day)"
        gfx.set_font(None, self.dims.title_font_size)
        gfx.font.use_bold = True
        self.bitmap.text_box((x, y, self.bitmap.width, y + self.dims.title_font_size), vehicle_name, halign="left", valign="center", use_baseline=True)
        y += gfx.font.height + gfx.font.baseline
        self.bitmap.gfx_pop()
        return x, y

    def _render_month_box(self, x, y, month_n):
        bm, gfx = self._gfx_push()
        w, h = bm.width, self.dims.month_h
        box = self._compute_month_box(month_n, x, y, w, h)
        box.y += self.dims.padding
        self._render_weekend_markers(box)
        self._render_midnight_markers(box)
        _x, _y = bm.rectangle((box.x, box.y, box.x + box.w, box.y + box.h), fill=None)
        self._gfx_pop()
        return _x, _y

    def _render_month_name(self, x, y, month_n):
        bm, gfx = self._gfx_push()
        w, h = bm.width, self.dims.month_h
        box = self._compute_month_box(month_n, x, y, w, h)
        box.y += self.dims.padding*2
        _x, _y = bm.text_box((box.x, box.y, box.x + box.w, box.y + self.dims.month_font_size), box.start.strftime("%B %Y"), halign="center", valign="center", use_baseline=True)
        self._gfx_pop()
        return _x, _y

    def _render_month_names(self, x, y, vehicle, vehicle_trips):
        if self._trip.hide_months:
            return x, y
        for month_n in range(0, self.nmonths):
            _x, _y = self._render_month_name(x, y, month_n)
        return _x, _y

    def _render_month_boxes(self, x, y, vehicle, vehicle_trips):
        for month_n in range(0, self.nmonths):
            _x, _y = self._render_month_box(x, y, month_n)
        return _x, _y

    def render(self, force: bool) -> bool:
        bm = self.bitmap
        gfx = bm.gfx_push()
        bm.clear()
        gfx.set_font(None, self.dims.title_font_size)
        if not self.trips:
            bm.text(f"No {self._trip.vehicle_nickname} trips found", 0, 0)
            return True
        (x, y) = (0, 0)
        vehicle = self.vehicles[self._trip.vehicle_nickname]
        _, y0 = self._render_vehicle_name(x, y, vehicle.nickname, self.trips)
        _, y1 = self._render_month_names(x, y0, vehicle, self.trips)
        _, y2 = self._render_month_boxes(x, y1, vehicle, self.trips)
        _, y3 = self._render_trips(x, y1, vehicle, self.trips, STATUS_LIST)
        _, y4 = self._render_today_marker(x, y1, vehicle, self.trips)
        y = y2 + self.dims.padding*2
        
        return True

    def exec(self) -> bool:
        if not self.timer.is_timedout(): 
            return False
            # return is_dirty # early exit if not timed out
        self.timer.reset(self._trip.refresh_time)
        rows = self.turo_db.get_all_where(TuroTripsTable, f"vehicle_nickname='{self._trip.vehicle_nickname}'", order_by="trip_start")
        self.trips = []
        for row in rows:
            trip = DefaultMunch.fromDict(row.__dict__)
            del trip["_sa_instance_state"] # we dont need the id field
            if trip.trip_status in ("Blocked", "Booked", "In-progress", "Completed", "Personal"):
                self.trips.append(trip)
        rows = self.turo_db.get_all_where(TuroVehiclesTable, f"nickname='{self._trip.vehicle_nickname}'")
        rows = sorted(rows, key=lambda x: x.vehicle_id)
        self.vehicles = DefaultMunch()
        for row in rows:
            vehicle = DefaultMunch.fromDict(row.__dict__)
            self.vehicles[vehicle.nickname] = vehicle
        return True # state changed