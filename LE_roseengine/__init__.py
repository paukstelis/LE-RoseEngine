# coding=utf-8
from __future__ import absolute_import

import octoprint.plugin
import octoprint.filemanager
import octoprint.filemanager.util
import octoprint.util
from octoprint.events import Events
import re
import sys
import os
import time
import subprocess
import threading
import logging
import numpy as np
import math
import shutil
from svgpathtools import *
from itertools import zip_longest
from . import geometric
from . import profiles
import json
import plotly.graph_objects as go
class RoseenginePlugin(octoprint.plugin.SettingsPlugin,
    octoprint.plugin.AssetPlugin,
    octoprint.plugin.StartupPlugin,
    octoprint.plugin.SimpleApiPlugin,
    octoprint.plugin.EventHandlerPlugin,
    octoprint.plugin.TemplatePlugin,
):

    def __init__(self):
        self.axis = 'X'
        self.datafolder = None
        self.a_inc = 0.5
        self.running = False
        self.inject = None
        self.recording = False
        #contains all the raw values that can be transformed into working values
        self.rock_main = {"type": None}
        self.pump_main = {"type": None}
        self.rock_work = []
        self.pump_work = []
        self.working_x = []
        self.working_z = []
        self.working_angles = []
        self.working_mod = []
        self.recorded = []
        self.last_position = None
        self.chunk = 10
        self.buffer = 0
        self.buffer_received = True
        self.line_count = 500
        np.set_printoptions(suppress=True,precision=3)
        self.b_adjust = False
        self.moveB = False
        self.bref = 0.0
        self.trinamic = False

        self.jobThread = None
        self.buffer = None
        self.feedcontrol =  {"current": 0, "next": 0}
        self.start_coords = {"x": None, "z": None, "a": None, "b":None}
        self.cum_inject = {"X": 0.0, "Z": 0.0}
        self.ms_threshold = 100
        self.bf_target = 60

        self.rpm = 0.0
        self.updated_rpm = 0.0
        self.rpm_lock = threading.Lock()
        self.phase = 0
        self.r_amp = 1.0
        self.p_amp = 1.0
        self.pump_invert = False
        self.forward = True
        self.i_feed = 0

        self.auto_reset = False
        self.need_reset = False
        self.relative_return = False
        self.rr = False
        self.reset_cmds = False
        self.state = None
        self.stopping = False

        self.rock_para = False
        self.pump_para = False

        self.ellipse = None
        self.ecc_offset = 0.0

        self.use_scan = None
        self.scan_file = None
        self.spline = None
        self.a_spline = None
        self.pump_profile = None
        #Curvilinear parameters
        self.curve = {"active" : False, "diffs" : [], "min": 0.0, "max": 0.0, "length": 0.0, "spiral": 0.0, "x": [],"z": [], "ellipse" : False}
        self.curve_mm_rev = 0.0
        self.curve_recip = True
        self.curve_stepdown = 0.0
        #self.curve_dir = "l2r"
        self.curve_start = 0.0
        self.curve_stop = 0.0
        self.curve_end = False   #end reciprocation after that pass
        self.curve_spiral_start = 0.0
        self.curve_sprial_end = 0.0
        self.c_ellipse = False
        self.r_ellipse = False
        #curvilinear b-follow
        self.curve_b_follow = True
        self.b_tool_radius = 120.0
        self.bmin = -90.0
        self.bmax = 90.0
        self.maxB = 10.0

        self.write_mode = False
        self.inch = False

        #geometric chuck
        self.geo = geometric.GeometricChuck()
        self.geo_radii = []
        self.geo_angles = []
        self.geo_depth = None
        self.geo_points = 6000
        self.geo_thresh = 500
        self.geo_interp = 6000
        self.radial_depth = 0
        self.gcode_geo = False
        self.geo_cutdepth = 0.0
        self.geo_stepdown = 0.0
        self.geo_feedrate = 0.0
        self.geo_plunge = 0.0

        #laser
        self.laser_mode = False
        self.laser = False
        self.laser_feed = 0
        self.laser_base = 0
        self.laser_delay = 0
        self.laser_delay = 0
        #laser settings
        self.power_correct = False
        self.max_correct = 3
        self.min_correct = 0.5
        self.use_m3 = False
        self.laser_start = False
        self.laser_stop = False

        #coordinate tracking
        self.current_a = 0.0
        self.current_b = 0.0
        self.current_x = 0.0
        self.current_z = 0.0

        #plotly
        self.go = go

        #backlash
        self.dir_track = {"X": 0, "Z": 0, "xbl": 0.0, "zbl": 0.0}

    def initialize(self):
        self.datafolder = self.get_plugin_data_folder()
        self._event_bus.subscribe("LATHEENGRAVER_SEND_POSITION", self.get_position)
        #self._event_bus.unsubscribe...

        self.a_inc = float(self._settings.get(["a_inc"]))
        self.chunk  = int(self._settings.get(["chunk"]))
        self.bf_target = int(self._settings.get(["bf_threshold"]))
        self.ms_threshold = int(self._settings.get(["ms_threshold"]))
        self.auto_reset = bool(self._settings.get(["auto_reset"]))
        self.geo_points = int(self._settings.get(["geo_points"]))
        self.geo_thresh = int(self._settings.get(["geo_thresh"]))
        self.geo_interp = int(self._settings.get(["geo_interp"]))
        self.relative_return = bool(self._settings.get(["relative_return"]))
        self.power_correct = bool(self._settings.get(["power_correct"]))
        self.max_correct = float(self._settings.get(["max_correct"]))
        self.min_correct = float(self._settings.get(["min_correct"]))
        self.use_m3 = bool(self._settings.get(["use_m3"]))
        self.laser_start = bool(self._settings.get(["laser_start"]))
        self.laser_stop = bool(self._settings.get(["laser_stop"]))
        self.laser_delay = int(self._settings.get(["laser_delay"]))
        self.exp = bool(self._settings.get(["exp"]))
        self.geo_cutdepth = float(self._settings.get(["geo_cutdepth"]))
        self.geo_stepdown = float(self._settings.get(["geo_stepdown"]))
        self.geo_feedrate = float(self._settings.get(["geo_feedrate"]))
        self.geo_plunge = float(self._settings.get(["geo_plunge"]))
        self.reset_priority = self._settings.get(["reset_priority"])
        self.use_zdiff = bool(self._settings.get(["use_zdiff"]))
        self.axis_rules = self._settings.get(["axis_rules"])
        self.inch = self._settings.get(["inch"])
        self.i_feed = float(self._settings.get(["i_feed"]))
        #remove these so a reload won't overwrite...but where to get current settings? write a json?
        self.curve_mm_rev = float(self._settings.get(["mm_rev"]))
        self.curve_stepdown = float(self._settings.get(["curve_stepdown"]))
        self.curve_retract = bool(self._settings.get(["curve_retract"]))
        self.curve_retract_extra = float(self._settings.get(["curve_retract_extra"]))
        self.curve_default_dir = float(self._settings.get(["default_dir"]))
        #zero, left to right; one, right to left
        self.show_injects = bool(self._settings.get(["show_injects"]))
        #trinamic
        self.trinamic = self._settings.global_get(["plugins","latheengraver","trinamic"])
        #backlash
        #self.dir_track["xbl"] = float(self._settings.get(["xbl"]))
        #self.dir_track["zbl"] = float(self._settings.get(["zbl"]))
        
        #spindle control
        self.spindle_control = bool(self._settings.get(["spindle_control"]))

        storage = self._file_manager._storage("local")
        
        if storage.folder_exists("rosette"):
            self._logger.info("rosette folder exists")
        else:
            storage.add_folder("rosette")
            templates_folder = os.path.join(self._settings.getBaseFolder("uploads"), "rosette")
            source_folder = os.path.join(self._basefolder, "static", "rosette")
            if os.path.exists(source_folder):
                for file_name in os.listdir(source_folder):
                    if file_name.endswith(".svg"):
                        source_file = os.path.join(source_folder, file_name)
                        destination_file = os.path.join(templates_folder, file_name)
                        shutil.copy(source_file, destination_file)
                        self._logger.info(f"Copied {file_name} to rosette folder")

    def get_settings_defaults(self):
        return dict(
            a_inc=0.5,
            chunk=5,
            bf_threshold=80,
            ms_threshold=10,
            auto_reset=True,
            geo_stages=3,
            geo_points=6000,
            geo_thresh=500,
            geo_interp=6000,
            relative_return=False,
            power_correct=False,
            laser_start=False,
            laser_stop=False,
            laser_delay=0,
            max_correct=10,
            min_correct=0.0001,
            r_radius=50,
            r_stage=10,
            r_phase=False,
            r_phase_v=45,
            exp=False,
            geo_cutdepth=1.0,
            geo_stepdown=1.0,
            geo_feedrate=800,
            geo_plunge=200,
            reset_priority="none",
            use_zdiff = False,
            axis_rules=[],
            inch=False,
            i_feed=0,
            mm_rev=0.2,
            curve_stepdown=0.0,
            curve_retract=False,
            curve_retract_extra=0.0,
            default_dir=0,
            show_injects=True,
            last_run = [],
            spindle_control = False
            )
    
    def get_template_configs(self):
        return [
            dict(type="settings", name="Rose Engine", custom_bindings=False)
        ]
    
    def on_settings_save(self, data):
        octoprint.plugin.SettingsPlugin.on_settings_save(self, data)
        self.initialize()

    def get_extension_tree(self, *args, **kwargs):
        return {'model': {'png': ["png", "dxf", "jpg", "jpeg", "gif", "txt", "stl", "svg", "json", "clr"]}}

    def get_assets(self):
        return {
            "js": ["js/roseengine.js", "js/plotly-latest.min.js", "js/roseengine_settings.js"],
            "css": ["css/roseengine.css"],
        }
    
    def on_event(self, event, payload):
        if event == "plugin_latheengraver_send_position":
            self.get_position(event, payload)

        if event == "UpdateFiles":
            #get all file lists
            data = dict(
                func="refresh"
            )
            self._plugin_manager.send_plugin_message("roseengine", data)

    def get_position(self, event, payload):
        self.current_x = payload["x"]
        self.current_z = payload["z"]
        self.current_a = payload["a"]
        self.current_b = payload["b"]
        self.buffer = payload["bf"]
        self.state = payload["state"]
        laser_mode = bool(payload["laser"])
        if laser_mode != self.laser_mode:
            self._logger.info(f"laser_mode is {laser_mode} and self.laser_mode is {self.laser_mode}")
            self._logger.info("Laser mode changed")
            self._plugin_manager.send_plugin_message("roseengine", dict(laser=laser_mode))
            self.laser_mode = laser_mode
        #self._logger.info(payload["state"])
        self.buffer_received = True
        
        if self.state == "Idle" and self.stopping:
            self.stopping =  False
        
        if self.reset_cmds and self.state == "Idle":
            #self._printer.commands(self.reset_cmds)
            self._reset_gcode()

    def angle_from_center(self, x, y, cx, cy):
        angle_rad = math.atan2(y - cy, x - cx)
        return (math.degrees(angle_rad) + 360) % 360

    def distance_from_center(self, x, y, cx, cy):
        return math.hypot(x - cx, y - cy)

    def load_curve(self, SVG):
        profiles.convert_svg(self, SVG)
        self.curve["active"] = True

    def create_working_path(self, rosette, amp):
        rl = rosette["radii"]
        an = rosette["angles"]
        radii = np.array(rl)
        radii = np.append(radii,radii[0])
        angles = np.array(an)
        angles = np.append(angles, 360.0)
        angles = np.deg2rad(angles)
        angles = np.unwrap(angles)
        angles = np.degrees(angles)
        #remove radii modification here and move to rosette load
        #radii = np.array(radii) * amp
        # Calculate differences
        radius_diffs = np.diff(radii)
        angle_diffs = np.diff(angles)
        working = {"radii": radius_diffs, "angles": angle_diffs}
        wl = len(working["radii"])
        al = len(working["angles"])
        self._logger.debug(f"Created working set with lengths: r={wl}, a={al}")
        self._logger.debug(f"Radii sum: {np.sum(radius_diffs)}")
        return working
    
    def _geometric(self, data):
        radii = []
        angles = []
        #reset geo
        self.geo = geometric.GeometricChuck()
        for stage in data:
            if stage["radius"] > 0:
                self.geo.add_stage(radius=stage["radius"],
                                p=stage["p"],
                                q=stage["q"],
                                phase=np.radians(stage["phase"])
                                )
                self._logger.debug("Added stage")

        periods = self.geo.required_periods()
        self._logger.debug(f"Periods: {periods}")
        t, angles, radii = self.geo.generate_polar_path(num_points=self.geo_points, t_range=(0, 2*np.pi * periods))
        avg_a_inc = np.mean(np.abs(angles))
        if avg_a_inc < 0.05:
            msg=dict(title="Angle Error",
                      text="The average angular displacement is too low. Decrease the sample number and try again.",
                      type="warning")
            self.send_le_error(msg)
            return
        angles = np.unwrap(angles)
        angles = np.degrees(angles)
        self._logger.debug("Unrolled angles:")
        self._logger.debug(angles)
        #calculate min, max
        max_radius = np.max(radii)
        min_radius = np.min(radii)
        max_idx = np.argmax(radii)

        rosette = {
            "radii": radii,
            "angles": angles,
            "max_radius": max_radius,
            "min_radius": min_radius,
            "type": "geometric"
        }

        return rosette

    def _parametric_sine(self, data):
        wave = data["wave_type"]
        amplitude = float(data["amp"])
        num_peaks = int(data["peak"])
        phase_shift = float(data["phase"])
        radii = []
        angles = []
        phase_shift_rad = math.radians(phase_shift)
        for deg in np.arange(0, 360, self.a_inc):
            radians = math.radians(deg)
            if wave == "sin":
                displacement = amplitude * math.sin(num_peaks * radians + phase_shift_rad)
            elif wave == "tri":
                # Triangle wave, centered at zero
                displacement = amplitude * (2 / math.pi) * np.arcsin(np.sin(num_peaks * radians + phase_shift_rad))
            elif wave == "square":
                # Square wave: sign of sine
                displacement = amplitude * np.sign(np.sin(num_peaks * radians + phase_shift_rad))
            elif wave == "saw":
                # Sawtooth wave: ramp from -amplitude to +amplitude
                # Normalize angle to [0, 2pi) for each period
                period = 2 * math.pi / num_peaks
                value = ((radians + phase_shift_rad) % period) / period
                displacement = amplitude * (2 * value - 1)
            else:
                displacement = 0
            angles.append(deg)
            radii.append(displacement)

        if len(radii) > 0:
            max_idx = int(np.argmax(radii))
            radii = np.roll(radii, -max_idx)
            angles = np.roll(angles, -max_idx)
            angle_offset = angles[0]
            angles = (angles - angle_offset) % 360
        
        rosette = {
            "radii": radii,
            "angles": angles,
            "max_radius": None,
            "min_radius": None,
            "type": "parametric"
        }

        return rosette
    
    def _ellipse_rad(self, angle):
        angle_rad = np.deg2rad(angle)
        a = self.ellipse["a"]
        ratio = self.ellipse["ratio"]
        b = a / ratio
        
        r = (a * b) / np.sqrt((b * np.cos(angle_rad))**2 + (a * np.sin(angle_rad))**2)
        return r

    def do_trinamic(self):
        self.line_count = 500
        self._printer.commands(["M911"], force=True)

    def _update_injection(self, cmd: str, axis_val: tuple) -> str:
        axis, delta = axis_val
        orig_cmd = cmd

        insert_pattern = re.compile(r'(F)\s*([-+]?[0-9]*\.?[0-9]+)')
        insert_match = insert_pattern.search(cmd)

        if self.i_feed and insert_match:
            old_f = float(insert_match.group(2))
            new_f = old_f / self.i_feed
            def repl_f(m):
                return f"{m.group(1)}{new_f:.1f}"
            cmd = insert_pattern.sub(repl_f, cmd, count=1)
            self._logger.info(f"Injected feed ratemod: {new_f} and command: {cmd}")

        axis_updates = [(axis, delta)]
        if self.moveB and axis in ("X", "Z"):
            b_angle = math.radians(self.current_b - self.bref) *-1
            self._logger.debug(f"Calculated b-angle: {np.angle(b_angle)}")
            x_delta = delta * math.cos(b_angle)
            z_delta = delta * math.sin(b_angle)
            axis_updates = [("X", x_delta), ("Z", z_delta)]
            self._logger.debug(f"moveB active: axis={axis}, delta={delta}, B={self.current_b}, Xcomp={x_delta:.4f}, Zcomp={z_delta:.4f}")
        
        for ax, dval in axis_updates:
            if abs(dval) < 1e-6:
                continue
            ax_pattern = re.compile(rf'({ax})([-+]?[0-9]*\.?[0-9]+)')
            match = ax_pattern.search(cmd)
            if match:
                old_val = float(match.group(2))
                new_val = old_val + dval
                cmd = ax_pattern.sub(f"{ax}{new_val:.4f}", cmd, count=1)
            else:
                insert_str = f"{ax}{dval:.4f} "
                insert_match = insert_pattern.search(cmd)
                if insert_match:
                    idx = insert_match.start()
                    cmd = cmd[:idx] + insert_str + cmd[idx:]
                else:
                    cmd = cmd.rstrip() + ' ' + insert_str.strip()

            if ax in self.cum_inject and self.show_injects:
                self.cum_inject[ax] += dval
                self._logger.debug(f"cum_inject[{ax}] = {self.cum_inject[ax]:.4f}")
                self._plugin_manager.send_plugin_message("latheengraver", dict(type='clear_all'))
                data = dict(title="Injected distances", text=f"Cumulative injected distance since last start\nX={self.cum_inject['X']:0.3f}, Z={self.cum_inject['Z']:0.3f}", hide=False, type="info")
                self.send_le_error(data)
        self._logger.info(f"injected, orig: {orig_cmd}, new: {cmd}")
        return cmd
    
    def resample_offset(self, radii, angles, offset=0.0, reversal_step_threshold=3.0):
        radii  = np.asarray(radii,  dtype=float)
        angles = np.asarray(angles, dtype=float)

        # ── Cartesian shift ──────────────────────────────────────────────────────
        ang_rad = np.deg2rad(angles)
        x = radii * np.cos(ang_rad)
        y = radii * np.sin(ang_rad)
        x2 = x + offset          # eccentric offset along X only
        y2 = y

        # ── Back to polar ────────────────────────────────────────────────────────
        offset_radii   = np.hypot(x2, y2)
        offset_radians = np.arctan2(y2, x2)
        offset_radians = np.unwrap(offset_radians)          # fix ±π wrap-arounds
        offset_angles  = np.rad2deg(offset_radians)

        # Normalise so the first sample sits at 0°
        offset_angles -= offset_angles[0]

        # ── Direction-reversal diagnostic ────────────────────────────────────────
        diffs       = np.diff(offset_angles)
        abs_diffs   = np.abs(diffs)
        n_reversals = int(np.sum(diffs < 0))

        # Target sample count – match what load_rosette / _parametric_sine produce
        n_target      = len(np.arange(0, 360, self.a_inc))
        median_step   = float(np.median(abs_diffs))
        threshold     = reversal_step_threshold * median_step

        if n_reversals == 0:
            loop_angles = np.append(offset_angles, offset_angles[-1] + median_step)
            loop_radii  = np.append(offset_radii,  offset_radii[0])
            uniform_angles = np.arange(0, 360, self.a_inc)
            uniform_radii  = np.interp(uniform_angles, loop_angles, loop_radii)
            return uniform_radii, uniform_angles

        dense_x = [x2[0]]
        dense_y = [y2[0]]

        for i in range(len(x2) - 1):
            if abs_diffs[i] > threshold:
                # Number of extra points needed to subdivide the large step
                n_insert = int(np.ceil(abs_diffs[i] / median_step)) - 1
                for k in range(1, n_insert + 1):
                    t = k / (n_insert + 1)
                    dense_x.append(x2[i] + t * (x2[i + 1] - x2[i]))
                    dense_y.append(y2[i] + t * (y2[i + 1] - y2[i]))
            dense_x.append(x2[i + 1])
            dense_y.append(y2[i + 1])

        dense_x = np.array(dense_x)
        dense_y = np.array(dense_y)

        # Recompute polar from the densified Cartesian points
        dense_radii  = np.hypot(dense_x, dense_y)
        dense_rads   = np.arctan2(dense_y, dense_x)
        dense_rads   = np.unwrap(dense_rads)
        dense_angles = np.rad2deg(dense_rads)
        dense_angles -= dense_angles[0]

        t_src = np.linspace(0.0, 1.0, len(dense_radii))
        t_dst = np.linspace(0.0, 1.0, n_target)
        uniform_radii  = np.interp(t_dst, t_src, dense_radii)
        uniform_angles = np.interp(t_dst, t_src, dense_angles)

        return uniform_radii, uniform_angles

    def resample_path_to_polar(self, path, center=None, radial_offset=0.0):
        if not center:
            N_CENTROID = 2000
            t_vals = np.linspace(0.0, 1.0, N_CENTROID, endpoint=False)
            pts = np.array([[path.point(t).real, path.point(t).imag] for t in t_vals])
            x_pts = pts[:, 0]
            y_pts = pts[:, 1]

            bb_cx = (x_pts.min() + x_pts.max()) / 2.0
            bb_cy = (y_pts.min() + y_pts.max()) / 2.0
            angles_sort = np.arctan2(y_pts - bb_cy, x_pts - bb_cx)
            sort_idx = np.argsort(angles_sort)
            x_pts = x_pts[sort_idx]
            y_pts = y_pts[sort_idx]

            x_next = np.roll(x_pts, -1)
            y_next = np.roll(y_pts, -1)
            cross = x_pts * y_next - x_next * y_pts
            A = 0.5 * np.sum(cross)

            if abs(A) < 1e-10:
                #stick with bounding box
                cx = bb_cx
                cy = bb_cy
                self._logger.debug(f"Below threshold, cx, cy: {cx}, {cy}")
            else:
                cx = np.sum((x_pts + x_next) * cross) / (6.0 * A)
                cy = np.sum((y_pts + y_next) * cross) / (6.0 * A)
                self._logger.debug(f"Calculated centroid cx, cy: {cx}, {cy}, Bounding box center, {bb_cx}, {bb_cy}")
        else:
            cx = center[0]
            cy = center[1]

        radii = []
        angles = []
        N_STEPS = 10000
        ANGLE_STEP = self.a_inc
        t_values = np.linspace(0, 1, N_STEPS+1)
        last_angle = None
        first_angle = None

        for idx, t in enumerate(t_values):
            pt = path.point(t)
            x, y = pt.real, pt.imag
            angle = self.angle_from_center(x, y, cx, cy)
            radius = self.distance_from_center(x, y, cx, cy)

            if last_angle is None:
                # First point
                radii.append(radius)
                angles.append(0.0)
                last_angle = angle
                first_angle = angle
                continue

            # Compute relative angle from first point
            rel_angle = (angle - first_angle + 360) % 360

            # Check if we've crossed the next ANGLE_STEP
            prev_rel_angle = (last_angle - first_angle + 360) % 360
            angle_diff = rel_angle - prev_rel_angle

            # Handle wrap-around
            if angle_diff < -180:
                angle_diff += 360
            elif angle_diff > 180:
                angle_diff -= 360

            if abs(angle_diff) >= ANGLE_STEP:
                radii.append(radius)
                angles.append(rel_angle)
                last_angle = angle
        return angles, radii

    def _apply_backlash(self, axis, delta):
        """Relative-move backlash comp. Adds backlash amount when direction reverses."""
        if delta == 0:
            return delta
        sign = 1 if delta > 0 else -1
        last_dir = self.dir_track.get(axis, 0)
        bl_amt = self.dir_track.get("xbl" if axis == "X" else "zbl", 0.0)
        if last_dir != 0 and last_dir != sign and bl_amt:
            delta += sign * bl_amt
        self.dir_track[axis] = sign
        return delta

    def _backlash_adjust_absolute(self, axis, target, current):
        """Absolute-move backlash comp (for reset_gcode). Adjusts target when direction reverses."""
        delta = target - current
        if delta == 0:
            return target
        sign = 1 if delta > 0 else -1
        last_dir = self.dir_track.get(axis, 0)
        bl_amt = self.dir_track.get("xbl" if axis == "X" else "zbl", 0.0)
        if last_dir != 0 and last_dir != sign and bl_amt:
            target += sign * bl_amt
        self.dir_track[axis] = sign
        return target

    def load_rosette(self, filepath, type):
        folder = self._settings.getBaseFolder("uploads")
        #filename = f"{folder}/{filepath}"
        filename = os.path.join(folder, filepath)
        ext = os.path.splitext(filename)[1].lower()
        radii = []
        angles = []
        special_case = False

        if ext == ".clr":
            try:
                angles = []
                radii = []
                with open(filename, "r") as f:
                    lines = f.readlines()
                # ignore first line (header) and parse subsequent lines
                for line in lines[1:]:
                    line = line.strip()
                    if not line:
                        continue
                    parts = re.split(r'\s+', line)
                    if len(parts) < 2:
                        continue
                    try:
                        ang = float(parts[0])
                        rad = 25.4 * float(parts[1])
                    except ValueError:
                        continue
                    angles.append(ang)
                    radii.append(rad)
                if not angles:
                    raise ValueError("No numeric data found in CLR file")
                
            except Exception as e:
                self._logger.error(f"Failed to read/parse CLR file {filename}: {e}", exc_info=True)
                raise
        
        if ext == ".dxf":
            try:
                path, attributes = profiles.dxf_to_path(filename)
                path = path[0]
                center = None  # Could add DXF center detection if needed
                angles, radii = self.resample_path_to_polar(path, center)
            except Exception as e:
                self._logger.error(f"Failed to read/parse DXF file {filename}: {e}", exc_info=True)
                raise
               
        if ext == ".svg":
            paths, attributes = svg2paths(filename)
            path = paths[0]  # assume single path
            center = None
            for a in attributes:
                if a["id"] == "center":
                    center = (float(a["cx"]), float(a["cy"]))
                    break

            angles, radii = self.resample_path_to_polar(path, center)
        
        radii = np.array(radii)
        angles = np.array(angles)

        # Roll so largest radius is first
        max_idx = np.argmax(radii)
        radii = np.roll(radii, -max_idx)
        angles = np.roll(angles, -max_idx)

        # Offset angles so first is 0
        angle_offset = angles[0]
        self._logger.debug(f"First angle is: {angles[0]}")
        angles = (angles - angle_offset) % 360

        # Detect if the path is going in reverse (large jump between first and second angle)
        if len(angles) > 1:
            angle_jump = (angles[1] - angles[0]) % 360
            if angle_jump > 180:
                radii = radii[::-1]
                angles = angles[::-1]
                angle_offset = angles[0]
                angles = (angles - angle_offset) % 360
                self._logger.debug("Angle Jump!")
        
        if (
            len(radii) > 1 and
            np.isclose(radii[0], radii[-1]) and
            np.isclose(angles[0], angles[-1])
        ):
            radii = radii[:-1]
            angles = angles[:-1]
            self._logger.debug("Removing last point...")
         
        expected_points = int(360 / self.a_inc)
        self._logger.debug(f"Expected points: {expected_points}, angle length: {len(angles)}")
        uniform_angles = np.arange(0, 360, self.a_inc)
        
        if len(angles) < expected_points:
            self._logger.debug("Running interpolation...")
            # Interpolate radii to uniform angles
            # Ensure angles are sorted for interpolation
            sort_idx = np.argsort(angles)
            sorted_angles = angles[sort_idx]
            sorted_radii = radii[sort_idx]
            # Use np.interp, which wraps at 360
            uniform_radii = np.interp(uniform_angles, sorted_angles, sorted_radii)
            angles = uniform_angles
            radii = uniform_radii

            # Roll so the largest radius is at index 0, then normalize angles so index 0 == 0°
            max_idx = int(np.argmax(radii))
            self._logger.debug(f"Interpolation: max_idx={max_idx}, max_radius={radii[max_idx]:.3f}, angle_at_max={angles[max_idx]:.6f}")
            radii = np.roll(radii, -max_idx)
            angles = np.roll(angles, -max_idx)
            # Normalize relative to first angle and keep values in [0,360)
            angles = (angles - angles[0]) % 360
            angles[0] = 0.0
            # Reduce floating noise
            angles = np.round(angles, 6)
            self._logger.debug(f"Post-interp first_angle={angles[0]}, first_radius={radii[0]:.3f}")
        
        elif len(angles) > expected_points and ext == ".svg":
            special_case = True

        #if self.ecc_offset and type == "rock":
        #    radii, angles = self.resample_offset(radii, angles, self.ecc_offset)

        max_radius = np.max(radii)
        min_radius = np.min(radii)
        self._logger.debug(f"First/last radii/angle: {radii[0]} {angles[0]} {radii[-1]} {angles[-1]}")

        rosette = {
            "type": type,
            "radii": radii,
            "angles": angles,
            "max_radius": max_radius,
            "min_radius": min_radius,
            "type": "svg"
        }

        if special_case:
            rosette["special"] = True
        else:
            rosette["special"] = False

        self._logger.debug(f"radii length:{len(radii)}")
        self._logger.debug(f"angle length:{len(angles)}")
        self._logger.debug(rosette)
        return rosette
    
    def _geometric_thread(self):
        self._logger.info("Starting geometric thread")
        #get avg. angular change for feed calc
        avg_a_inc = np.mean(np.abs(self.geo_angles))
        self._logger.debug(f"Average angular displacement: {avg_a_inc}")
        try:
            bf_target = self.bf_target
            dir = "" if self.forward else "-"
            #this reverses direction, but would also have to reverse list to truly be in reverse
            degrees_sec = (self.rpm * 360) / 60
            degrees_chunk = self.chunk * self.a_inc
            loop_start = None
            loop_end = None
            cmdlist = []
            cmd_buffer = []
            #cmdlist.append("G92 A0")
            if self.laser_mode and self.laser_start:
                lc = "M4"
                if self.use_m3:
                    lc="M3"
                cmdlist.append(f"{lc} S{self.laser_base}")
                if self.laser_delay:
                    cmdlist.append(f"G4 P{self.laser_delay/1000}")
                self.laser = True
            #cmdlist.append("M3 S1000")
            #used for laser radius tracking
            track_z = self.start_coords["z"]

            while self.running:
                self.buffer = 0
                degrees_sec = (self.rpm * 360) / 60
                degrees_chunk = self.chunk * avg_a_inc
                time_unit = avg_a_inc/degrees_sec * 1000 #ms
                tms = round(time.time() * 1000)
                self.feedcontrol["current"] = tms
                self._logger.debug("AT THE START")
                #first chunk will be full size
                #next_interval = time_unit*self.chunk
                next_interval = int(degrees_chunk / degrees_sec * 1000)  # in milliseconds
                self.feedcontrol["next"] = self.feedcontrol["current"] + next_interval
                #self._logger.info(f"Next interval at {self.rpm} RPM, {next_interval}, bf_target {bf_target}")
                current_angle = 0
                for i in range(0, len(self.geo_radii), self.chunk):
              
                    with self.rpm_lock:
                        if self.updated_rpm > 0:
                            #self._logger.info("Updating RPM")
                            self.rpm = self.updated_rpm
                            self.updated_rpm = 0.0
                            degrees_sec = (self.rpm * 360) / 60
                            next_interval = int(degrees_chunk / degrees_sec * 1000)  

                    feed = (360/avg_a_inc) * self.rpm
                    rchunk = self.geo_radii[i:i+self.chunk]
                    achunk = self.geo_angles[i:i+self.chunk]
                    xchunk = self.geo_depth[i:i+self.chunk]
                    chunk_distance = 0
                                        
                    for c in range(0, len(rchunk)):
                        a = achunk[c]
                        z = rchunk[c]
                        x = xchunk[c]
                        if self.b_adjust:
                            bangle = math.radians(self.current_b - self.bref) *-1
                            x = x*math.cos(bangle) + z*math.sin(bangle)
                            z = -z*math.sin(bangle) + z*math.cos(bangle)
                        track_z = track_z + z
                        cmdlist.append(f"G93 G91 G1 X{x:0.3f} A{a:0.3f} Z{z:0.3f} F{feed:0.1f}")
                        if self.laser_mode and self.laser:
                            #calculate the chunk distance
                            arc = track_z * math.radians(a)
                            chunk_distance = chunk_distance + math.sqrt(arc**2 + x**2 + z**2)
                    if self.laser and chunk_distance and self.power_correct:
                        #figure out scaling of power here
                        calc_time = len(rchunk) / (feed) #time in minutes to complete chunk
                        nf = chunk_distance/calc_time #calculated feed
                        sf = nf/self.laser_feed 
                        if sf < self.min_correct:
                            sf = self.min_correct
                        if sf > self.max_correct:
                            sf = self.max_correct
                        scaled = int(self.laser_base * sf)
                        if cmdlist[0].startswith("G93"):
                            cmdlist[0] = cmdlist[0] + f" S{scaled}"

                    #All modifications should be PRE injection
                    if self.inject:
                        if not isinstance(self.inject, tuple) and self.inject.startswith("S"):
                            m = re.search(r"S\s*=?\s*([0-9]+)", self.inject, re.IGNORECASE)
                            if m:
                                val = int(m.group(1))
                                # set laser state and base power
                                if val == 0:
                                    self.laser = False
                                    cmdlist.append("S0")
                                else:
                                    self.laser = True
                                    self.laser_base = val
                                    lc = "M4"
                                    if self.use_m3:
                                        lc="M3"
                                    cmdlist.append(f"{lc} S{val}")
                                    self._logger.info(f"Injected laser power command M4 S{val}, laser={'on' if self.laser else 'off'}")
                            else:
                                self._logger.warning(f"Unrecognized S-inject format: {self.inject}")
                            self.inject = None
                        else:
                            cmdlist[-1] = self._update_injection(cmdlist[-1], self.inject)
                            self.inject = None
                    # Loop until we are ready to send the next chunk
                    if not self.write_mode:
                        tms = round(time.time() * 1000)
                        while self.feedcontrol["next"] - tms > self.ms_threshold or self.buffer < bf_target:
                                time.sleep(self.ms_threshold/2000)
                                tms = round(time.time() * 1000)
                                if not self.running:
                                    break

                        #self._logger.info(f"buffer is now at {self.buffer}")
                        self._printer.commands(cmdlist)
                        self.buffer_received = False
                    else:
                        cmd_buffer.extend(cmdlist)
                    #in case RPM has changed
                    degrees_sec = (self.rpm * 360) / 60
                    next_interval = int(degrees_chunk / degrees_sec * 1000)
                    self.feedcontrol["current"] = round(time.time() * 1000)
                    self.feedcontrol["next"] = self.feedcontrol["current"] + next_interval
                    cmdlist = []
                    if self.trinamic:
                        self.line_count = self.line_count - self.chunk
                        #self._logger.info(f"Line count={self.line_count}")
                        if self.line_count <= 0:
                            cmdlist.append("M911")
                            self.line_count = 500
                    if not self.running:
                        break
                if self.laser and self.laser_stop:
                    self.running = False
                    self._logger.debug("Stopping from laser_stop")
                    cmd_buffer.append("S0")
                    self._printer.commands(["S0"])
                if self.write_mode:
                    self.running = False
                    self.rosette_gcode(cmd_buffer)
                
        except Exception as e:
            self._logger.error(f"Exception in job thread: {e}", exc_info=True)
        self._logger.info("Geometric Thread ended")
        if self.laser: #just a safety, will also send M5
            self._printer.commands(["S0"])


    def _start_geo(self):
        self.trinamic = self._settings.global_get(["plugins","latheengraver","trinamic"])
        self.line_count = 500
        self.rock_work = []
        self.pump_work = []
        self._logger.debug("Starting geometric job")
        self.start_coords["x"] = self.current_x
        self.start_coords["z"] = self.current_z
        self.start_coords["a"] = self.current_a
        self.start_coords["b"] = self.current_b
        self.running = True

        radii = np.array(self.rock_main["radii"])
        angles = np.array(self.rock_main["angles"])
        num_points = len(radii)
        num_samples = self.geo_interp

        if num_points < self.geo_thresh:
            # Convert polar to Cartesian
            x = radii * np.cos(np.radians(angles))
            y = radii * np.sin(np.radians(angles))

            # Parameterize by cumulative path length
            ds = np.sqrt(np.diff(x)**2 + np.diff(y)**2)
            s = np.concatenate(([0], np.cumsum(ds)))

            # Interpolate to X points along the path
            s_uniform = np.linspace(0, s[-1], num_samples)
            x_new = np.interp(s_uniform, s, x)
            y_new = np.interp(s_uniform, s, y)

            # Convert back to polar
            new_radii = np.sqrt(x_new**2 + y_new**2)
            new_angles = np.degrees(np.unwrap(np.arctan2(y_new, x_new)))
        else:
            new_radii = radii
            new_angles = angles

        if self.gcode_geo:
            #back to cartesian!
            self.geo_gcode(new_radii, new_angles)
            self.running = False
            return

        #remove last value here
        new_radii = new_radii[:-1]
        new_angles = new_angles[:-1]
        # Calculate differences
        radius_diffs = np.diff(new_radii)
        angle_diffs = np.diff(new_angles)
        if len(angle_diffs) < 1000:
            for each in angle_diffs:
                self._logger.debug(each)

        #this seems to have been mostly corrected by unwraping, but leaving it in for now
        large_jumps = np.where(np.abs(angle_diffs) > 180)[0]
        if large_jumps.size > 0:
            self._logger.info(f"Large angle diff (>180 deg) at indices: {large_jumps}, values: {angle_diffs[large_jumps]}")
            msg=dict(title="Design Problem",
                      text="This design has a large angular jump. This is a known bug. Recreate your design with a fewer number of sample points.",
                      type="warning")
            self.send_le_error(msg)
            return
        # Append wrap-around difference
        radius_diffs = np.append(radius_diffs, new_radii[0] - new_radii[-1])
        #handles if we are travelling in the negative direction
        wrap_diff = new_angles[0] - new_angles[-1]
        wrap_diff = (wrap_diff + 180) % 360 - 180
        angle_diffs = np.append(angle_diffs, wrap_diff)
        #angle_diffs = np.append(angle_diffs, (new_angles[0] - new_angles[-1]) % 360 )

        self.geo_radii = radius_diffs
        self.geo_angles = angle_diffs
        self.geo_depth = np.zeros_like(self.geo_radii)

        if self.radial_depth:
            max_r = np.max(new_radii)
            depth_vals = np.zeros_like(self.geo_radii, dtype=float)

            for idx, z in enumerate(new_radii):
                if max_r and max_r != 0:
                    frac = z / max_r
                    if self.radial_depth < 0:
                        x = frac * self.radial_depth
                    else:
                        x = - (1.0 - frac) * (self.radial_depth)
                depth_vals[idx] = x
            if depth_vals.size:
                depth_diffs = np.roll(depth_vals, -1) - depth_vals
                self.geo_depth = depth_diffs
                self._logger.debug(self.geo_depth)
        self._logger.debug("Geo radii diffs: %s", self.geo_radii)
        self._logger.debug("Geo angle diffs: %s", self.geo_angles)
        self.need_reset = True
        self.jobThread = threading.Thread(target=self._geometric_thread).start()

    def _job_thread(self):  
        self._logger.info("Starting job thread")
        self._plugin_manager.send_plugin_message("latheengraver", dict(type='clear_all'))
        self.cum_inject = {"X": 0.0, "Z" : 0.0}
        #self.dir_track = {"X" : -1, "Z" : -1, "xbl": 0.0, "zbl": 0.05}
        #phase offsets applied here to the working array
        phasecmds = []
        pump_rad_start = 0
        if self.pump_offset and self.pump_main["type"]:
            #base the roll on self.a_inc
            roll = int(self.pump_offset/self.a_inc)
            #determine absolute value at this position from main
            zero_pump = self.pump_main["radii"][0]
            pump_rad_start = zero_pump - self.pump_main["radii"][roll]
            
            self.working_x = np.roll(self.working_x, roll)
            phasecmds.append(f"G0 G91 X{pump_rad_start:0.4f}")
            self._logger.debug(f"pump phase offset X value: {pump_rad_start}, phasecmds: {phasecmds}")

        if len(self.curve["diffs"]):
            self._logger.debug(self.curve)

        try:
            bf_target = self.bf_target
            degrees_sec = (self.rpm * 360) / 60
            degrees_chunk = self.chunk * self.a_inc
            loop_start = None
            loop_end = None
            cmdlist = []
            cmd_buffer = []
            #cmdlist.append("G92 A0")
            ovality_z = 0 #this is how far we have already moved Z at any point
            if self.laser_mode and self.laser_start:
                lc = "M4"
                if self.use_m3:
                    lc="M3"
                cmdlist.append(f"{lc} S{self.laser_base}")
                if self.laser_delay:
                    cmdlist.append(f"G4 P{self.laser_delay/1000}")
                self.laser = True
            else:
                if self.spindle_control:
                    cmdlist.append("M3")
                    cmdlist.append("G4 P3")
            if len(phasecmds) > 0:
                cmdlist.extend(phasecmds)
                self._logger.debug(f"Phase commands added, cmdlist is: {cmdlist}")
            track = {"x": self.start_coords["x"],
                      "z": self.start_coords["z"],
                      "a": self.start_coords["a"],
                      "b": 0.0}
            
            if not self.forward:
                self.working_angles = self.working_angles*-1
                #reverse the spiral direction so it gets added to a moves
                #if self.curve["spiral"]:
                #    self.curve["spiral"] = self.curve["spiral"]*-1
            count = 0
            while self.running: 

                self.buffer = 0
                degrees_sec = (self.rpm * 360) / 60
                degrees_chunk = self.chunk * self.a_inc
                time_unit = self.a_inc/degrees_sec * 1000 #ms
                tms = round(time.time() * 1000)
                if loop_start:
                    self._logger.debug(f"loop time ms: {tms - loop_start}")
                    self._logger.debug(f"Z-positiong at loop: {track['z']}")
                    if self.curve["active"]:
                        idx = self.curve["idx"]
                        self._logger.debug(f"curve idx: {idx} curve X: {self.curve['x'][idx]} curve Z: {self.curve['z'][idx]}")
                loop_start = tms
                self.feedcontrol["current"] = tms
                
                next_interval = int(degrees_chunk / degrees_sec * 1000)  # in milliseconds
                self.feedcontrol["next"] = self.feedcontrol["current"] + next_interval
                current_angle = 0
                #calculate mfactor for each revolution. This works much nicer
                if self.curve["ellipse"] and len(self.curve["diffs"]):
                    reversed_pass = self.curve["dir"] != self.curve["start_dir"]
                    use_reverse = self.r_ellipse != reversed_pass
                    diffs_len = len(self.curve["diffs"])
                    rev_idx = self.curve["idx"]
                    if use_reverse:
                        self.curve["mfactor"] = (diffs_len - rev_idx) / diffs_len
                    else:
                        self.curve["mfactor"] = rev_idx / diffs_len
                else:
                    self.curve["mfactor"] = 1.0

                #right now self.working is just rock, pump, mod 
                for i in range(0, len(self.working_angles), self.chunk):
                    with self.rpm_lock:
                        if self.updated_rpm > 0:
                            #self._logger.info("Updating RPM")
                            self.rpm = self.updated_rpm
                            self.updated_rpm = 0.0
                            degrees_sec = (self.rpm * 360) / 60
                            next_interval = int(degrees_chunk / degrees_sec * 1000)  
                    feed = (360/self.a_inc) * self.rpm
                    zchunk = self.working_z[i:i+self.chunk]
                    achunk = self.working_angles[i:i+self.chunk]
                    xchunk = self.working_x[i:i+self.chunk]
                    modchunk = self.working_mod[i:i+self.chunk]
                    curvechunk = []
                    curve_idxs = []   # NEW: parallel array tracking actual curve index per curvechunk element
                    debug_break = False
                    if self.curve["active"] and len(self.curve["diffs"]):      
                        diffs = self.curve["diffs"]
                        dirn = self.curve["dir"]
                        while len(curvechunk) < len(achunk):
                            idx = self.curve["idx"]
                            need = len(achunk) - len(curvechunk)
                            take = diffs[idx:idx + need]
                            curvechunk.extend(take)
                            curve_idxs.extend(range(idx, idx + len(take)))   # NEW
                            self.curve["idx"] = idx + len(take)
                            spiral_inc = self.curve["spiral_inc"]*idx
                            if self.curve["idx"] >= len(diffs):
                                if debug_break:
                                    self.running = False
                                if self.curve_recip:
                                    if self.curve_end:
                                        self.curve["active"] = False
                                        self.curve_end = False
                                    else:
                                        self.curve["dir"] = dirn*-1
                                        self.curve["idx"] = 0
                                        self.curve["diffs"] = np.flip(diffs * -1)
                                        if self.curve_b_follow:
                                            self.curve["b_diffs"] = np.flip(diffs * -1)
                                        self.curve["x"] = np.flip(self.curve["x"])
                                        self.curve["z"] = np.flip(self.curve["z"])
                                        
                                        if self.curve_stepdown and not self.inject and self.curve["active"]:
                                            self.inject = ("Z", -float(self.curve_stepdown))
                                            self._logger.debug("Pass done, injecting step down")
                                        continue
                                else:
                                    self.curve["active"] = False
                                    break

                        curvechunk = curvechunk[:len(achunk)]
                        curve_idxs = curve_idxs[:len(achunk)]   # NEW
                    else:
                        curvechunk = []
                        curve_idxs = []   # NEW
                    chunk_distance = 0
                    #tofix
                    current_angle = track["a"]
                    adecimals = 6
                    b = 0.0
                    for c in range(0, len(achunk)):
                        a = achunk[c]
                        z = zchunk[c]
                        x = xchunk[c]
                        m = modchunk[c]

                        if self.b_adjust:
                            bangle = math.radians(self.current_b - self.bref) *-1
                            x = x*math.cos(bangle) + z*math.sin(bangle)
                            z = -x*math.sin(bangle) + z*math.cos(bangle)

                        if len(curvechunk) and c < len(curvechunk):
                            try:
                                point_idx = curve_idxs[c]   # NEW: correct per-point index
                                z = z + curvechunk[c]
                                x = x + (self.curve["xstep"] * self.curve["dir"])
                                if self.curve["spiral"]:
                                    adecimals = 10
                                    a = a + self.curve["spiral"] + spiral_inc

                                if self.curve_b_follow:
                                    b_delta = self.curve["b_diffs"][point_idx] if point_idx < len(self.curve["b_diffs"]) else 0.0
                                    new_b = track["b"] + b_delta
                                    if (new_b > 0 and new_b > self.bmax) or (new_b < 0 and new_b < self.bmin) or (abs(new_b) >= self.maxB):
                                        b = 0
                                    else:
                                        old_rad = math.radians(track["b"])
                                        new_rad = math.radians(new_b)

                                        # Even function of B: zero at B=0, increasingly negative
                                        # as |B| grows, same sign/behavior for +B and -B.
                                        comp_x = -self.b_tool_radius * (math.sin(new_rad) - math.sin(old_rad))
                                        comp_z = self.b_tool_radius * (math.cos(new_rad) - math.cos(old_rad))
                                        #self._logger.debug(f"comp_x: {comp_x}, comp_z: {comp_z}")
                                        x += comp_x
                                        z += comp_z
                                        b = b_delta
                                        track["b"] = new_b
                                else:
                                    b = 0.0

                                '''
                                if self.curve["ellipse"]:
                                    # default: circular -> elliptical as idx increases, relative to the direction we started in.
                                    # r_ellipse reverses that mapping.
                                    # If we're currently reciprocating opposite to start_dir, the mapping flips again.
                                    reversed_pass = self.curve["dir"] != self.curve["start_dir"]
                                    use_reverse = self.r_ellipse != reversed_pass

                                    if use_reverse:
                                        mfactor = (len(self.curve["diffs"]) - point_idx) / len(self.curve["diffs"])
                                    else:
                                        mfactor = point_idx / len(self.curve["diffs"])
                                    m = m * mfactor
                                    self._logger.info(f"Mfactor is {mfactor:0.2f}, m is {m:0.2f}, modchunk val is {modchunk[c]}")
                                '''
                                if self.curve["ellipse"]:
                                    m = m * self.curve["mfactor"]
                                    #self._logger.info(f"Mfactor is {self.curve['mfactor']:0.2f}, m is {m:0.2f}, modchunk val is {modchunk[c]}")

                            except Exception as e:
                                self._logger.error(
                                    f"Curve step error: {type(e).__name__}: {e} | "
                                    f"c={c}, len(curvechunk)={len(curvechunk)}, "
                                    f"idx={self.curve.get('idx')}, dir={self.curve.get('dir')}, "
                                    f"spiral={self.curve.get('spiral')}, spiral_inc={self.curve.get('spiral_inc')}",
                                    exc_info=True
                                )
                        #need a guard on this or clutching will make the ellipse start
                        if self.ellipse: #default scenario
                            z = z + m

                        #THIS IS NO LONGER USED
                        if self.use_scan:
                            #just assume we are doing pumping
                            zdiff = profiles.ovality_mod(self,track["x"],track["a"])
                            tx = track["x"]
                            ta = track["a"]
                            delta_ov = zdiff - ovality_z
                            z = z + delta_ov
                            ovality_z = zdiff
                            #self._logger.info(f"Zdiff is {zdiff} delta_ov is {delta_ov}")
                        
                        if self.laser_mode and self.laser:
                            #calculate the chunk distance
                            arc = track["z"] * math.radians(self.a_inc)
                            chunk_distance = chunk_distance + math.sqrt(arc**2 + x**2 + z**2)
                        
                        #should make this conditional with a setting
                        x = self._apply_backlash("X", x)
                        z = self._apply_backlash("Z", z)

                        track["z"] = track["z"] + z
                        track["x"] = track["x"] + x
                        track["a"] = track["a"] + a
                        #track["b"] = track["b"] + b
                        if self.curve_b_follow:
                            cmdlist.append(f"G93 G91 G1 X{x:0.6f} A{a:0.{adecimals}f} B{b:0.{adecimals}f} Z{z:0.6f} F{feed:0.1f}")
                        else:
                            cmdlist.append(f"G93 G91 G1 X{x:0.6f} A{a:0.{adecimals}f} Z{z:0.6f} F{feed:0.1f}")

                    if self.laser and chunk_distance and self.power_correct:
                        #figure out scaling of power here
                        calc_time = len(achunk) / (feed) #time in minutes to complete chunk
                        nf = chunk_distance/calc_time #calculated feed
                        sf = nf/self.laser_feed
                        if sf < self.min_correct:
                            sf = self.min_correct
                        if sf > self.max_correct:
                            sf = self.max_correct
                        scaled = int(self.laser_base * sf)
                        self._logger.debug(f"calc time: {calc_time}, nf: {nf}, sf: {sf}, scaled: {scaled}")
                        if cmdlist[0].startswith("G93"):
                            cmdlist[0] = cmdlist[0] + f" S{scaled}"
                    
                    #All modifications should be PRE injection
                    if self.inject:
                        if not isinstance(self.inject,tuple) and self.inject.startswith("S") and self.laser_mode:
                            m = re.search(r"S\s*=?\s*([0-9]+)", self.inject, re.IGNORECASE)
                            if m:
                                val = int(m.group(1))
                                # set laser state and base power
                                if val == 0:
                                    self.laser = False
                                    cmdlist.append("S0")
                                else:
                                    self.laser = True
                                    self.laser_base = val
                                    lc = "M4"
                                    if self.use_m3:
                                        lc="M3"
                                    cmdlist.append(f"{lc} S{val}")
                                    self._logger.info(f"Injected laser power command M4 S{val}, laser={'on' if self.laser else 'off'}")
                            else:
                                self._logger.warning(f"Unrecognized S-inject format: {self.inject}")
                            self.inject = None
                        else:
                            cmdlist[-1] = self._update_injection(cmdlist[-1], self.inject)
                            self.inject = None
                    # Loop until we are ready to send the next chunk
                    if not self.write_mode:
                        tms = round(time.time() * 1000)
                        while self.feedcontrol["next"] - tms > self.ms_threshold or self.buffer < bf_target:
                                time.sleep(self.ms_threshold/2000)
                                tms = round(time.time() * 1000)
                                if not self.running:
                                    break
                        self._printer.commands(cmdlist)
                        self.buffer_received = False
                    else:
                        cmd_buffer.extend(cmdlist)
                    #in case RPM has changed
                    degrees_sec = (self.rpm * 360) / 60
                    time_unit = self.a_inc/degrees_sec * 1000 #ms
                    next_interval = int(degrees_chunk / degrees_sec * 1000)
                    self.feedcontrol["current"] = round(time.time() * 1000)
                    self.feedcontrol["next"] = self.feedcontrol["current"] + next_interval
                    cmdlist = []
                    self.last_position = i

                    if self.trinamic:
                        self.line_count = self.line_count - self.chunk
                        #self._logger.info(f"Line count={self.line_count}")
                        if self.line_count <= 0:
                            cmdlist.append("M911")
                            self.line_count = 500

                    if not self.running:
                        self._logger.debug(f"tracked position, X: {track['x']}, Z: {track['z']}, A: {track['a']}")
                        break
                if self.laser and self.laser_stop:
                    self.running = False
                    cmd_buffer.append("S0")
                    self._printer.commands(["S0"])
                if self.write_mode:
                    self.running = False
                    self.rosette_gcode(cmd_buffer)
                

                count += 1
        except Exception as e:
            self._logger.error(f"Exception in job thread: {e}", exc_info=True)
        self._logger.info("Thread ended")
        if self.laser:
            self._printer.commands(["S0"])

    def _start_job(self):
        self.trinamic = self._settings.global_get(["plugins","latheengraver","trinamic"])
        self.line_count = 500
        self._logger.info(f"Trinamic is: {self.trinamic}")
        if self.running:
            return
        self.rock_work = []
        self.pump_work = []
        working_z = []
        working_x = []
        working_angles = []
        if self.rock_main and self.rock_main["type"] == "geometric":
            self._start_geo()
            return
        #additional array, might want to rethink how this works
        modifier = []
        mod_array = np.array(modifier)
        self.curve_end = False
        
        if self.pump_main["type"]:
            self.pump_work = self.create_working_path(self.pump_main, self.p_amp)
            #Other modifictions
            if self.pump_invert:
                self.pump_work["radii"] = np.array(self.pump_work["radii"])*-1
            working_x = self.pump_work["radii"]
            working_angles = self.pump_work["angles"]
        else:
            working_x = np.zeros_like(self.rock_main["radii"])

        if self.rock_main["type"]:
            #this is now a dict with radii and angle keys
            self.rock_work = self.create_working_path(self.rock_main, self.r_amp)
            working_z = self.rock_work["radii"]
            #default to rock containing our angle set
            working_angles = self.rock_work["angles"]
        else:
            working_z = np.zeros_like(self.pump_main["radii"])

        #handle curvilinear, no good way to know that a file is loaded and we are going touse it.
        if len(self.curve["x"]) and not self.pump_main["type"]: #just indicates it is loaded and not vestigial
            #self.curve['active'] = True
            #rename start and stop
            if self.curve_start > self.curve_stop:
                large,small = self.curve_start, self.curve_stop
            else:
                large,small = self.curve_stop, self.curve_start

            #resample/truncate between start/stop
            samples_per_rev = max(1, int(round(360 / self.a_inc)))
            mm_per_step = self.curve_mm_rev / samples_per_rev
            xdist = large-small
            #samples = int(xdist / mm_per_step)
            sample_positions = np.arange(small,large+(mm_per_step/2), mm_per_step, dtype=float) 
            #sample_positions = np.clip(sample_positions, small, large)
            curve_z = self.curve["spline"](sample_positions)
            #update X and Z
            self.curve["x"] = sample_positions
            self.curve["z"] = curve_z

            self.curve["xstep"] = self.curve_mm_rev/(360/self.a_inc)
            self.curve["idx"] = 0
            self.curve["diffs"] = np.diff(self.curve["z"])
            self.curve["min"] = np.min(self.curve["z"])
            self.curve["max"] = np.max(self.curve["z"])
            
            #b-axis - experimental
            if self.curve_b_follow:
                x_arr = self.curve["x"]
                z_arr = self.curve["z"]
                n = len(x_arr)
                slope = np.zeros(n)
                slope = self.curve["spline"].derivative()(x_arr)
                tangent_angles = np.degrees(np.arctan2(slope, 1.0))
                self.curve["b_angles"] = tangent_angles
                self.curve["b_diffs"] = np.diff(tangent_angles, prepend=tangent_angles[0])
            else:
                self.curve["b_angles"] = np.zeros_like(self.curve["diffs"])
                self.curve["b_diffs"] = np.zeros_like(self.curve["diffs"])

            self._logger.debug(self.curve)
            #only if we have elliptical settings CHANGE ME LATER
            if self.ellipse and self.c_ellipse:
                self.curve["ellipse"] = True
            else:
                self.curve["ellipse"] = False

            #reverse direction if stop is less than start
            if self.curve_start > self.curve_stop:
                self.curve["dir"] = -1
                self.curve["start_dir"] = -1
                self.curve["diffs"] = np.flip(self.curve["diffs"]*-1)
                self.curve["b_diffs"] = np.flip(self.curve["b_diffs"]*-1) 
            else:
                self.curve["dir"] = 1
                self.curve["start_dir"] = 1

            if self.full_calc:
                thesteps = int(self.curve["length"]/mm_per_step)
            else:
                thesteps = len(self.curve['diffs'])

            self.curve["spiral"] = 0.0
            self.curve["spiral_inc"] = 0.0
            if self.curve_spiral_start:
                if self.curve_spiral_end:
                    self.curve["spiral"] = self.curve_spiral_start / thesteps
                    end_spiral = self.curve_spiral_end / thesteps
                    self.curve["spiral_inc"] = (end_spiral-self.curve["spiral"])/thesteps
                else:
                    self.curve["spiral"] = self.curve_spiral_start / thesteps
                    self.curve["spiral_inc"] = 0.0
               
        if self.ellipse:
            e_vals = []
            for deg in np.arange(0, 360, self.a_inc):
                e_rad = self._ellipse_rad(deg)
                e_vals.append(e_rad)
            #difference values
            e_a = np.array(e_vals)
            mod_array = np.roll(e_a, -1) - e_a
        else:
            mod_array = np.zeros_like(working_z)
        
        self.working_x = working_x
        self.working_z = working_z
        self.working_angles = working_angles
        self.working_mod = mod_array

        if self.ecc_offset and self.pump_main["type"] and self.rock_main["type"]:
            self.working_x = np.zeros_like(working_z)
            msg = dict(
                        title="Warning!",
                        text="Eccentric offset of rocking rosette with a pumping rosette is not compatible. Ignoring pumping.",
                        type="warning")
            self.send_le_error(msg)

        self.start_coords["x"] = self.current_x
        self.start_coords["z"] = self.current_z
        self.start_coords["a"] = self.current_a
        self.start_coords["b"] = self.current_b
        self.running = True
        self._logger.debug(f"Sum of Z movements: {np.sum(working_z)}")
        #self._logger.debug(working_angles)
        self._logger.debug(f"Sum of X movements: {np.sum(working_x)}")
        self.need_reset = True
        self.jobThread = threading.Thread(target=self._job_thread).start()

    def _reset_gcode(self):
        self.pump_profile = None
        gcode = []
        return_gcode = []
        #reset A modulo
        self._logger.debug(f"current_a: {self.current_a}")
        theA = self.current_a % 360
        if self.relative_return:
            self.rr = True
        gcode.append(f"G92 A{theA}")
        return_gcode.append(f"G92 A{theA}")
        x,z,a,b = self.start_coords["x"], self.start_coords["z"], self.start_coords["a"], self.start_coords["b"]
        self._logger.info(f"Start coords were: {x}, {z}, {a}, {b}")
        if a != 0.0:
            a = a % 360
        self._logger.info(f"Modulated A is {a}")
        #current position
        cx,cz,ca = self.current_x, self.current_z, self.current_a
        #difference
        dx,dz = x+cx, z+cz
        #handle curvilinear
        retract = ""
        if self.curve_retract and len(self.curve["diffs"]):
            #get Z difference from start relative to curvilinear
            curve_z_retract = self.curve["max"] - dz + self.curve_retract_extra
            #retract is relative...
            retract = f"G94 G91 G0 Z{curve_z_retract}"

        x_return = f"G94 G90 G0 X{x}"
        x_gcode = f"G94 G90 G0 SC_X"
        z_return = f"G94 G90 G0 Z{z}"
        z_gcode = f"G94 G90 G0 SC_Z"
        a_return = f"G94 G90 G0 A{a}"
        a_gcode = f"G0 A{a}"
        b_return = f"G94 G90 G0 B{b}"
        b_gcode = f"G0 B{b}"

        if self.reset_priority == "X" or self.reset_priority == "CURVE":
            gcode.append(retract)
            gcode.append(b_return)
            gcode.append(x_return)
            gcode.append(z_return)
            gcode.append(a_return)
            return_gcode.append(retract)
            return_gcode.append(b_gcode)
            return_gcode.append(x_gcode)
            return_gcode.append(z_return)
            return_gcode.append(a_gcode)

        if self.reset_priority == "Z":
            gcode.append(retract)
            gcode.append(z_return)
            gcode.append(x_return)
            gcode.append(a_return)
            return_gcode.append(retract)
            return_gcode.append(z_gcode)
            return_gcode.append(x_return)
            return_gcode.append(a_gcode)
           
        if self.reset_priority == "none":
            gcode.append(retract)
            gcode.append(f"G94 G90 G0 Z{z} X{x}")
            gcode.append(f"G0 A{a}")
            return_gcode.append(f"G94 G90 G0 SC_Z SC_X")
            return_gcode.append(f"G0 A{a}")

        gcode.append("STOPCAP")
        gcode.append("M30")
        self.reset_cmds = False
        self._logger.debug(gcode)
        self.need_reset = False

        self._plugin_manager.send_plugin_message('roseengine',  dict(reset='reset'))

        self._printer.commands(gcode)
        if self.relative_return and self.recording:
            self.recorded.extend(return_gcode)       

    def _stop_job(self):
        if not self.running:
            return
        self.running = False
        self.stopping = True

        if self.auto_reset:
            self.reset_cmds = True

    def _plotly_json(self,r,a,maxrad,minrad,diffrad=None,lc="black",t_just="left"):
        #Using the plotly Python library instead of JavaScript as it seems to handle
        #polar coordinates much better

        xval = 0.0 if t_just == "left" else 1.0

        fig = self.go.Figure()
        fig.add_trace(go.Scatterpolar(
            r=r,
            theta=a,  # plotly expects degrees
            mode='lines',
            line_color=lc,   
        ))

        #conditional text
        if diffrad:
            radtext = f"r max={maxrad:0.1f}<br>r min={minrad:0.1f}<br>r diff={diffrad:0.1f}"
        else:
            radtext = f"r max={maxrad:0.1f}<br>r min={minrad:0.1f}"

        fig.update_layout(
            margin = dict(
            l=30,
            r=30,
            b=10,
            t=40,
            pad=4
            ),
            polar=dict(
                radialaxis=dict(visible=False,showline=False,autorange=False,range=(0,maxrad*1.1)),
                angularaxis=dict(rotation=180, direction="clockwise",showline=False)
            ),
            showlegend=False,
            title=dict(
                text=radtext,
                font=dict(size=12),
                xanchor=t_just,
                yanchor='top',
                x=xval,
            )
            
        )

        return fig.to_plotly_json()
    
    def _plot_curve(self, lc):
        fig = self.go.Figure()

        x_vals = self.curve["x"]
        z_vals = self.curve["z"]
        b_vals = self.curve.get("b_angles", np.zeros_like(x_vals))

        fig.add_trace(go.Scatter(
            x=x_vals,
            y=z_vals,
            mode='lines',
            line_color=lc,
            customdata=b_vals,
            hovertemplate="X: %{x:.3f}<br>Z: %{y:.3f}<br>B: %{customdata:.3f}°<extra></extra>",
        ))

        # Default marker positions: 10% and 90% of the x range
        x_min, x_max = min(x_vals), max(x_vals)
        x_span = x_max - x_min
        start_x = x_min
        end_x   = x_max

        # Tall lines (y0/y1 far beyond paper bounds) so Y-axis dragging is invisible
        marker_line_style = dict(
            type="line",
            xref="x",
            yref="paper",
            y0=-50, y1=50,      # clips at plot edge — effectively X-only movement
            line=dict(width=2, dash="2px,2px,2px,2px"),
        )

        fig.add_shape(**marker_line_style, x0=start_x, x1=start_x,
                    line_color="green", name="start_marker")
        fig.add_shape(**marker_line_style, x0=end_x,   x1=end_x,
                    line_color="red",   name="end_marker")
        y_min, y_max = min(z_vals), max(z_vals)
        fig.update_xaxes(range=[x_min, x_max])
        fig.update_yaxes(
            range=[y_max,y_min],
            scaleanchor="x",
            scaleratio=1,
            autorange="reversed",
        )

        fig.update_layout(
            margin=dict(l=30, r=30, b=10, t=40, pad=4),
            showlegend=False,
            title=dict(),
        )
        self._logger.debug(f"start_x: {start_x} {x_min}, end_x{end_x} {x_max}, ymin/max: {y_min} {y_max}")
        return fig.to_plotly_json()

    def geo_gcode(self, radii, angles):
        self.gcode_geo = False
        gcode = []
        #to cartesian
        x = radii * np.cos(np.radians(angles))
        y = radii * np.sin(np.radians(angles))

        diam = 2 * np.max(radii)
        #step-down and depth-of-cut, feedrate
        sd = self.geo_stepdown
        cd = self.geo_cutdepth
        fr = self.geo_feedrate
        pr = self.geo_plunge

        # Calculate depth passes
        pass_info = divmod(cd, sd)
        passes = pass_info[0]
        last_pass_depth = pass_info[1]
        self._logger.debug(f"Last pass depth: {last_pass_depth}")
        if last_pass_depth:
            total_passes = int(passes + 1)
        else:
            total_passes = int(passes)

        #comments
        gcode.append("(Geometric chuck pattern written by LE-RoseEngine plugin)")
        gcode.append(f"(Design width/diameter: {diam})")
        gcode.append(f"(Cut depth: {cd}, Max step down: {sd}, Feedrate: {fr})")
        gcode.extend(["G21","G90","M3 S1000","G4 P1","G0 X0.0 Y0.0"])
        gcode.append(f"G0 Z5.0")
        #move to first position
        for depth in range(1,total_passes+1):
            tocut = depth*sd
            self._logger.debug(f"depth to cut: {tocut}")
            if tocut > cd and last_pass_depth != 0.0:
                tocut = tocut - sd + last_pass_depth
                self._logger.debug(f"modified depth to cut: {tocut}")
            gcode.append(f"(Starting cut at depth: -{tocut})")
            gcode.append(f"G0 X{float(x[0]):.3f} Y{float(y[0]):.3f}")
            gcode.append(f"G1 Z-{tocut:.3f} F{pr}")
            for i in range(1, len(x)):
                gcode.append(f"G1 X{float(x[i]):.3f} Y{float(y[i]):.3f} F{fr}")
            gcode.append(f"G0 Z5")
            gcode.append(f"G0 X0 Y0")
        
        
        gcode.append("M30")
        filename = time.strftime("%Y%m%d-%H%M") + "_geometric.gcode"
        path_on_disk = "{}/templates/{}".format(self._settings.getBaseFolder("uploads"), filename)
        with open(path_on_disk,"w") as newfile:
            #write in comment stuff here
            for line in gcode:
                newfile.write(f"\n{line}")
        self._plugin_manager.send_plugin_message('latheengraver',  dict(type='filerefresh'))

    def rosette_gcode(self, commands):
        filename = time.strftime("%Y%m%d-%H%M") + "_RE.gcode"
        path_on_disk = "{}/{}".format(self._settings.getBaseFolder("watched"), filename)
        #going to parse for axis swapping

        extras = []
        extras.append("( Gcode created by LatheEngraver RoseEngine plugin )")
        if self.rock_main["type"]:
            if self.rock_main["type"] != "parametric":
                extras.append(f"( Rock rosette, Max Radius: {self.rock_main['max_radius']:.2f}, Min. Radius: {self.rock_main['min_radius']:.2f} )")
            else:
                extras.append(f"( Parametric rocking Rosette )")
            if self.rock_main["type"] == "geometric":
                extras.append(f"( This is a geometric chuck design )")
        if self.pump_main["type"]:
            if self.pump_main["type"] != "parametric":
                extras.append(f"( Pump rosette, Max Radius: {self.pump_main['max_radius']:.2f}, Min. Radius: {self.pump_main['min_radius']:.2f} )")
            else:
                extras.append(f"( Parametric pumping Rosette )")
        extras.append("G94 G21")
        commands.append("G94 G90")

        # unit conversion prior to applying axis rules
        if self.inch:
            extras.append("( Converting X/Z from mm to inches )")
            extras.append("G20")
            mm_to_in = 1.0 / 25.4
            # convert only X and Z numeric values, leave A/B/F untouched
            conv_token = re.compile(r'([XZ])\s*([-+]?[0-9]*\.?[0-9]+)')
            converted = []
            for line in commands:
                def conv_repl(m):
                    axis = m.group(1)
                    val = float(m.group(2)) * mm_to_in
                    return f"{axis}{val:.6f}"
                converted.append(conv_token.sub(conv_repl, line))
            commands = converted
 
        rules = self._settings.get(["axis_rules"]) or []
        axis_map = {}
        sign_map = {}
        for r in rules:
            f = str(r.get("first","")).upper()
            t = str(r.get("second","")).upper()
            sg = str(r.get("sign","same")).lower()
            extras.append(f"( Original {f} axis is now {t} with {sg} sign )")
            if f and t:
                axis_map[f] = t
                sign_map[f] = -1 if sg == "inverse" else 1

        commands[:0] = extras
        token = re.compile(r'([XZAB])\s*([-+]?[0-9]*\.?[0-9]+)')
        swapped = []
        for line in commands:
            def repl(m):
                old = m.group(1)
                val = float(m.group(2))
                new = axis_map.get(old, old)
                val *= sign_map.get(old, 1)
                if not self.inch:
                    return f"{new}{val:.4f}"
                else:
                    return f"{new}{val:.6f}"
            swapped.append(token.sub(repl, line))

        with open(path_on_disk,"w") as newfile:
            #write in comment stuff here
            for line in swapped:
                newfile.write(f"\n{line}")
        
        self.write_mode = False
        self._plugin_manager.send_plugin_message('latheengraver',  dict(type='filerefresh'))

    def write_gcode(self):
        filename = time.strftime("%Y%m%d-%H%M") + "roseengine.gcode"
        path_on_disk = "{}/{}".format(self._settings.getBaseFolder("watched"), filename)
        if self.relative_return:
            #need this inserted after G92 A0
            self.recorded.insert(0, "G4 P1")
            self.recorded.insert(1,"STARTCAP")
        with open(path_on_disk,"w") as newfile:
            #write in comment stuff here
            for line in self.recorded:
                newfile.write(f"\n{line}")
        self.recorded = []
        self._plugin_manager.send_plugin_message('latheengraver',  dict(type='filerefresh'))

    def is_api_protected(self):
        return True
    
    def get_api_commands(self):
        return dict(
            start_job=[],
            stop_job=[],
            jog=[],
            load_rosette=[],
            get_arc_length=[],
            goto_start=[],
            clear=[],
            update_rpm=[],
            parametric=[],
            geometric=[],
            recording=[],
            laser=[],
            save_geo=[],
            curve=[],
            rename_geo=["index","name"],
            update_reset_priority=["reset_priority"],
        )
    
    def on_api_command(self, command, data):
        self._logger.debug(command)
        self._logger.debug(data)

        if command == "load_rosette":
            filePath = data["filepath"]
            type = data["type"]
            self.ecc_offset = float(data["ecc_offset"])
            rosette = self.load_rosette(filePath,type)
            s = rosette["special"]
            if type == "rock":
                self.r_amp = float(data["r_amp"])
                self.rock_main = rosette
                self.rock_main["radii"] = np.array(self.rock_main["radii"]) * self.r_amp

                if self.ecc_offset:
                    self.rock_main["radii"], self.rock_main["angles"] = self.resample_offset(
                        self.rock_main["radii"], self.rock_main["angles"], self.ecc_offset
                    )

                self.rock_main["max_radius"] = np.max(self.rock_main["radii"])
                self.rock_main["min_radius"] = np.min(self.rock_main["radii"])

                r = list(self.rock_main["radii"])
                r.append(r[0])
                a = list(self.rock_main["angles"])
                a.append(a[0])
                json_figure = self._plotly_json(r,
                                                a,
                                                self.rock_main["max_radius"],
                                                self.rock_main["min_radius"],
                                                diffrad=(self.rock_main["max_radius"] - self.rock_main["min_radius"]),
                                                t_just="left",
                                                lc="blue")
                data = dict(type="rock", special=s, graph=json_figure)
                
            elif type == "pump":
                #reset curvilinear here for safety
                self.curve = {"active" : False, "diffs" : [], "min": 0.0, "max": 0.0, "length": 0.0, "spiral": 0.0, "x": [],"z": [], "ellipse": False}
                self.p_amp = float(data["p_amp"])
                self.pump_main = rosette
                self.pump_main["radii"] = np.array(self.pump_main["radii"]) * self.p_amp
                self.pump_main["max_radius"] = np.max(self.pump_main["radii"])
                self.pump_main["min_radius"] = np.min(self.pump_main["radii"])
                r = list(self.pump_main["radii"])
                r.append(r[0])
                a = list(self.pump_main["angles"])
                a.append(a[0])
                json_figure = self._plotly_json(r,
                                                a,
                                                self.pump_main["max_radius"],
                                                self.pump_main["min_radius"],
                                                diffrad=(self.pump_main["max_radius"] - self.pump_main["min_radius"]),
                                                t_just="right",
                                                lc="green")
                data = dict(type="pump", special=s, graph=json_figure)
                #data = dict(type="pump", special=s, radii=r, angles=a, maxrad=self.pump_main["max_radius"], minrad=self.pump_main["min_radius"])
                #self._logger.info(f"Loaded pump rosette: {self.pump_main}")
            
            self._logger.debug(data)
            self._plugin_manager.send_plugin_message('roseengine', data)
            if s:
                msg = dict(
                        title="Rosette Warning",
                        text="The loaded rosette contains rotational direction changes. Any other loaded rosettes will be ignored",
                        type="warning")
                self.send_le_error(msg)
            return
        
        if command == "parametric":
            rose_type = data["type"]
            wave_type = data["wave_type"]
            amp = float(data["amp"])
            default_rad = float(data["default_radius"])
            peak = data["peak"]
            phase = data["phase"]
            self.ecc_offset = float(data['ecc_offset'])
            lc = "black"
            #do some stuff
            rosette = self._parametric_sine(data)
            self._logger.debug(rosette)

            if rose_type == "rock":
                self.rock_main = rosette
                self.rock_main["radii"] = np.array(rosette["radii"])+default_rad
                if self.ecc_offset:
                    self.rock_main["radii"], self.rock_main["angles"] = self.resample_offset(
                        self.rock_main["radii"], self.rock_main["angles"], self.ecc_offset
                    )
                lc = "blue"
            else:
                self.pump_main = rosette
                self.pump_main["radii"] = np.array(rosette["radii"])+default_rad
                lc = "green"

            r = np.array(rosette["radii"])
            a = (rosette["angles"])
            #just add to this so it looks reasonable when graphed
            maxrad = np.max(rosette["radii"])
            minrad = np.min(rosette["radii"])
            diffrad=maxrad-minrad
            r = list(r)
            r.append(r[0])
            a = list(a)
            a.append(a[0])
            json_figure = self._plotly_json(r,a,maxrad,minrad,diffrad=diffrad,lc=lc)
            returndata = dict(type=rose_type, radii=r, angles=a, special=False, graph=json_figure)
            self._plugin_manager.send_plugin_message('roseengine', returndata)
            return
        
        if command == "geometric":
            #list of stages
            self._logger.debug("Got geometric")
            stage_data = []
            for stage in data.get("stages", []):
                # Each stage should contain: p, q, radius, phase, internal
                stage_dict = {
                    "p": float(stage.get("p")),
                    "q": float(stage.get("q")),
                    "radius": float(stage.get("radius")),
                    "phase": float(stage.get("phase"))
                }
                stage_data.append(stage_dict)

            self.geo_points = int(data["samples"])
            self._logger.debug(stage_data)
            self._logger.debug(f"Sample points: {self.geo_points}")

            rosette = self._geometric(stage_data)
            self.rock_main = rosette
            r = list(self.rock_main["radii"])
            a = list(self.rock_main["angles"])
            s=True
            maxrad = self.rock_main["max_radius"]
            minrad = self.rock_main["min_radius"]
            diffrad = maxrad - minrad

            json_figure = self._plotly_json(r,a,maxrad,minrad,diffrad=diffrad,lc="black")
            returndata = dict(type="geo", special=s, graph=json_figure)
            self._plugin_manager.send_plugin_message('roseengine', returndata) 

        if command == "curve":
            path = data["path"]
            self.curve_mm_rev = float(data["mm_rev"])

            
            if path != "None":
                self.load_curve(path)
                #initial calculation of slopes/b-angles
                slope = self.curve["spline"].derivative()(self.curve["x"])
                tangent_angles = np.degrees(np.arctan2(slope, 1.0))
                self.curve["b_angles"] = tangent_angles

                json_figure = self._plot_curve(lc="black")
                returndata = dict(type="curve", graph=json_figure)
                self._plugin_manager.send_plugin_message('roseengine', returndata)

        if command == "rename_geo":
            import flask
            index = data.get("index")
            name = data.get("name")
            folder = self._settings.getBaseFolder("uploads")
            json_path = os.path.join(folder, "rosette", "saved_geos.json")
            try:
                with open(json_path, "r") as f:
                    geos = json.load(f)
                if not isinstance(geos, list) or index >= len(geos):
                    return flask.make_response("Invalid index", 400)
                geos[index]["timestamp"] = name
                with open(json_path, "w") as f:
                    json.dump(geos, f, indent=2)
                self._logger.info(f"Renamed geo entry {index} to '{name}'")
            except Exception as e:
                self._logger.error(f"Failed to rename geo entry: {e}", exc_info=True)
                return flask.make_response("Error", 500)
            return flask.make_response("OK", 200)
        
        if command == "save_geo":
            """
            Append current geometric chuck definition to uploads/rosette/saved_geos.json
            """
            try:
                if not hasattr(self, "geo") or not getattr(self.geo, "stages", None):
                    self._logger.warning("No geometric chuck stages available to save")
                    self._plugin_manager.send_plugin_message("roseengine", {"save_geo": "no_data"})
                    return

                rosette_dir = os.path.join(self._settings.getBaseFolder("uploads"), "rosette")
                os.makedirs(rosette_dir, exist_ok=True)
                file_path = os.path.join(rosette_dir, "saved_geos.json")

                entry = {
                    "timestamp": time.strftime("%Y-%m-%dT%H:%M:%S"),
                    "type": "geometric",
                    "periods": self.geo.required_periods() if hasattr(self.geo, "required_periods") else None,
                    "samples": self.geo_points,
                    "stages": []
                }
                for st in self.geo.stages:
                    phase_deg = float(math.degrees(st.phase)) if hasattr(st, "phase") else 0.0
                    entry["stages"].append({
                        "p": int(getattr(st, "p", 0)),
                        "q": int(getattr(st, "q", 1)),
                        "radius": float(getattr(st, "R", 0.0)),
                        "phase": phase_deg
                    })

                # load existing array
                if os.path.exists(file_path):
                    with open(file_path, "r") as f:
                        try:
                            data = json.load(f)
                            if not isinstance(data, list):
                                data = []
                        except Exception:
                            data = []
                else:
                    data = []

                data.append(entry)
                with open(file_path, "w") as f:
                    json.dump(data, f, indent=2)

                self._logger.info(f"Saved geometric chuck entry to {file_path}")
                self._plugin_manager.send_plugin_message("roseengine", dict(func="refresh"))
                #self._plugin_manager.send_plugin_message('latheengraver',  dict(type='filerefresh'))
            except Exception as e:
                self._logger.error(f"Failed to save geometric chuck: {e}", exc_info=True)
                #self._plugin_manager.send_plugin_message("roseengine", {"save_geo": "error", "error": str(e)})
            return
           
        if command == "start_job":
            if self.rock_main["type"] is None and self.pump_main["type"] is None:
                msg = dict(title="Load Pattern", text="You must have a loaded pattern before starting.", type="error")
                self.send_le_error(msg)
                return
            self.use_scan = False
            self.write_mode = bool(data["wm"])
            self.rpm = float(data["rpm"])
            self.r_amp = float(data["r_amp"])
            self.p_amp = float(data["p_amp"])
            self.forward = bool(data["forward"])
            self.pump_invert = bool(data["pump_invert"])
            self.pump_offset = float(data["pump_offset"])
            self.b_adjust = bool(data["b_adjust"])
            self.bref = float(data["bref"])
            self.moveB = bool(data["moveb"])
            self.laser_base = int(data["laser_base"]) #should these be dynamic?
            self.laser_feed = int(data["laser_feed"])
            self.radial_depth = float(data["radial_depth"])
            self.pump_profile = data["pump_profile"]
            self.gcode_geo = bool(data["gcode_geo"])
            self.curve_start = float(data["curve_start"])
            self.curve_stop = float(data["curve_stop"])
            self.curve_recip = bool(data["recip"]) 
            self.curve_spiral_start = float(data["helical1"])
            self.curve_spiral_end = float(data["helical2"])
            self.curve_mm_rev = float(data["mm_rev"])
            self.curve_retract = float(data["curve_retract"])
            self.curve_retract_extra = float(data["curve_retract_extra"])
            self.curve_stepdown = float(data["curve_stepdown"])
            self.curve_b_follow = bool(data["curve_b_follow"])
            self.b_tool_radius = float(data["b_tool_radius"])
            self.maxB = float(data["maxB"])
            self.bmin = float(data["bmin"])
            self.bmax = float(data["bmax"])
            self.full_calc = bool(data["full_calc"])
            self.c_ellipse = bool(data["c_ellipse"])
            self.r_ellipse = bool(data["r_ellipse"])

            self._logger.info("ready to start job")
            if float(data["e_ratio"]) != 1.0 and not self.rock_main["type"] == "geometric":
                rad = float(data["e_rad"])
                ratio = float(data["e_ratio"])
                self.ellipse = {"a" : rad, "ratio" : ratio }
            else:
                self.ellipse = None

            #Put all the current data to a setting, last_run
            
            self._settings.set(["last_run"], data)
            self._logger.debug(self._settings.get(["last_run"]))
            self._start_job()
            return

        if command == "stop_job":
            self._logger.info("stopping job")
            self._settings.set(["last_run"],[])
            self._stop_job()
            return

        if command == "jog":
            direction = data["direction"]
            dist = float(data["dist"])
            if direction == 'down':
                dir = "Z"
                dist=dist*-1

            elif direction == 'up':
                dir = "Z"

            elif direction == 'left':
                dir = "X"
                dist=dist*-1

            elif direction == 'right':
                dir = "X"
            
            elif direction == 'plus':
                dir = "A"

            elif direction == 'minus':
                dir = "A"
                dist=dist*-1

            if self.running and dir == "A":
                msg = dict(title="Rotation", text="Rotational movements not allowed while running", type="error")
                self.send_le_error(msg)
                return

            if self.running and abs(dist) > 5:
                msg = dict(title="Jog too large", text="Movements are restrict to 5mm or less while running", type="error")
                self.send_le_error(msg)
                return
            
            cmd = f"G94 G91 G21 G1 {dir}{dist} F1000"
            #if we are running, we can possibly just add to the last command in the chunk
            chunk_cmd = (dir, float(dist))
            if self.running:
                if not self.inject:
                    self.inject = chunk_cmd
                    #self._logger.info(f"Got inject: {chunk_cmd}")
                    return
            else:
                self._printer.commands(cmd)

        if command == "laser":
            self._logger.debug("Laser toggle")
            if not self.running:
                return
            if not self.laser:
                cmd = f"S{self.laser_base}"
                self.inject = cmd
                return
            else:
                cmd = "S0"
                self.inject = cmd
                return

        if command == "goto_start":
            if self.running:
                return
            self.reset_cmds = True
            return
        
        if command == "clear":
            if self.running:
                msg = {"title": "Stop First", "text": "You must stop the running job before clearing a rosette.", "type": "error"}
                self.send_le_error(msg)
                return
            if data["type"] == "rock":
                self.rock_main = {"type":None}
                self.rock_work = []
            if data["type"] == "pump":
                self.pump_main = {"type":None}
                self.pump_work = []
                self.curve = {"active" : False, "diffs" : [], "min": 0.0, "max": 0.0, "length": 0.0, "spiral": 0.0, "x": [],"z": [], "ellipse": False}

            return

        if command == "update_rpm":
            #coop update_rpm for other things
            self.moveB = bool(data["moveb"])
            #self.curve_end = bool(data["curve_end"])
            #curvilinear clutch
            if self.curve["active"] and bool(data["clutch"]) == False:
                self.curve["active"] = False
            if not self.curve["active"] and len(self.curve["diffs"]) and bool(data["clutch"]) == True:
                self.curve["active"] = True
            if bool(data["curve_end"]) == True:
                self.curve_end = True
                msg=dict(title="Ending reciprocation",
                      text="Reciprocation will end after this pass. The machine will continue running.",
                      type="info",
                      hide=False)
                self.send_le_error(msg)
            else:
                self.curve_end = False

            with self.rpm_lock:
                self.updated_rpm = float(data["rpm"])
            return
        
        if command == "recording":
            operation = data["op"]
            if operation == "start":
                if self.recording:
                    self.recording = False
                else:
                    self.recording = True
                self._logger.debug("Recording toggled")
                return
            if operation == "stop":
                self.write_gcode()
                self._logger.debug("Wrote recorded gcode")
                self.recording = False
                self.recorded = []
                #need to toggle button here
                returndata = dict(seticon="rec")
                self._plugin_manager.send_plugin_message('roseengine', returndata)
                return
            if operation == "trash":
                self.recorded = []
                self._logger.debug("Removed existing gcode")
                return

        if command == "update_reset_priority":
            valid = ("X", "Z", "CURVE")
            value = data.get("reset_priority")
            if value in valid:
                self.reset_priority = value
                self._settings.set(["reset_priority"], value)
                self._settings.save()
                self._logger.info(f"Reset priority updated to {value}")
            else:
                self._logger.warning(f"Invalid reset_priority value: {value}")
            return
                     
    def send_le_error(self, data):
        hide = data.get("hide", True)
        delay = data.get("delay", 10000)

        payload = dict(
            type="simple_notify",
            title=data["title"],
            text=data["text"],
            hide=hide,
            delay=delay,
            notify_type=data["type"]
        )

        self._plugin_manager.send_plugin_message("latheengraver", payload)

    def hook_gcode_sending(self, comm_instance, phase, cmd, cmd_type, gcode, *args, **kwargs):
        if self.stopping and self.state == "Run":
            return (None, )
        if self.recording and not self.rr:
            self.recorded.append(cmd)
        if cmd == "STOPCAP":
            self.rr = False
            return (None,)


    ##~~ Softwareupdate hook

    def get_update_information(self):
        return {
            "roseengine": {
                "displayName": "Roseengine Plugin",
                "displayVersion": self._plugin_version,

                # version check: github repository
                "type": "github_release",
                "user": "paukstelis",
                "repo": "LE-RoseEngine",
                "current": self._plugin_version,

                # update method: pip
                "pip": "https://github.com/paukstelis/LE-RoseEngine/archive/{target_version}.zip",
            }
        }

__plugin_name__ = "Roseengine Plugin"
__plugin_pythoncompat__ = ">=3,<4"  # Only Python 3

def __plugin_load__():
    global __plugin_implementation__
    __plugin_implementation__ = RoseenginePlugin()

    global __plugin_hooks__
    __plugin_hooks__ = {
        "octoprint.plugin.softwareupdate.check_config": __plugin_implementation__.get_update_information,
        "octoprint.filemanager.extension_tree": __plugin_implementation__.get_extension_tree,
        "octoprint.comm.protocol.gcode.sending": __plugin_implementation__.hook_gcode_sending,
    }
