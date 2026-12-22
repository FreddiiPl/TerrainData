from pathlib import Path
import pyvista as pv

import numpy as np
from pyproj import CRS, Geod, Transformer
import rasterio.transform
from scipy.ndimage import map_coordinates

import matplotlib.pyplot as plt
import matplotlib        as mpl
mpl.rcParams['axes.linewidth'] = 1.2
mpl.rcParams['xtick.direction'] = 'in'
mpl.rcParams['ytick.direction'] = 'in'
mpl.rcParams['xtick.top'] = False
mpl.rcParams['ytick.right'] = False
mpl.rcParams['xtick.minor.visible'] = False
mpl.rcParams['ytick.minor.visible'] = False
mpl.rcParams['font.weight'] = 'bold'
mpl.rcParams['font.size'] = 12
mpl.rcParams['axes.labelweight'] = 'bold'


class Terrain:

    def __init__(
            self,
        elevation: np.ndarray,
        transform: rasterio.Affine,
        crs: str,
        region=None,
        title: str = "Terrain Elevation Map"
    ):

        self.elevation = elevation
        self.transform = transform
        self.crs = crs
        self.region = region
        self.title = title
        
        self._to_raster = Transformer.from_crs("EPSG:4326", crs, always_xy=True)
        self._to_wgs84 = Transformer.from_crs(crs, "EPSG:4326", always_xy=True)
        
        self.distance: np.ndarray | None = None
        self.height_profile: np.ndarray | None = None
    

    @property
    def shape(self) -> tuple[int, int]:
        return self.elevation.shape
    
    
    def lon_lat_grids(self) -> tuple[np.ndarray, np.ndarray]:
        """Generates 2D longitude and latitude coordinate grids for every pixel."""
        rows, cols = np.indices(self.elevation.shape)
        xs, ys = rasterio.transform.xy(self.transform, rows, cols, offset="center")
        lons, lats = self._to_wgs84.transform(np.asarray(xs), np.asarray(ys))
        return (
            lons.reshape(self.elevation.shape),
            lats.reshape(self.elevation.shape),
        )


    def profile(
        self,
        p1: tuple[float, float],
        p2: tuple[float, float],
        npts: int = 1000,
    ) -> tuple[np.ndarray, np.ndarray]:
        
        if npts < 2:
            raise ValueError("npts must be at least 2.")

        geod = Geod(ellps="WGS84")
        interior_pts = geod.npts(p1[0], p1[1], p2[0], p2[1], npts - 2)
        coords = np.vstack([p1, interior_pts, p2]) if interior_pts else np.vstack([p1, p2])

        lons, lats = coords[:, 0], coords[:, 1]
        
        xs, ys = self._to_raster.transform(lons, lats)
        rows, cols = rasterio.transform.rowcol(self.transform, xs, ys, op=float)

        self.height_profile = map_coordinates(
            self.elevation,
            [rows, cols],
            order=1,
            mode="constant",
            cval=np.nan,
        )
        
        _, _, step_dists = geod.inv(lons[:-1], lats[:-1], lons[1:], lats[1:])
        self.distance = np.concatenate([[0.0], np.cumsum(step_dists) / 1000.0])

        return self.distance, self.height_profile
    
    
    def build_horizon_mask(
        self, 
        p1: tuple[float, float], 
        obs_height: float,
        az_step: float = 0.5, 
        d_step: float = 1,
        d_max: float = 5000,
        elev_min: float = 0
        ):
        
        azimuths = np.arange(0.0, 360.0, az_step)
        d = np.arange(d_step, d_max + d_step, d_step)
        
        
        plon, plat = p1
        pxs, pys = self._to_raster.transform(plon, plat)
        row, col = rasterio.transform.rowcol(self.transform, pxs, pys, op=float)
        coords = np.array([[row], [col]])
        pzs = map_coordinates(self.elevation, coords,
            order=1,mode="constant",cval=np.nan,
            )[0]
        
        if np.isnan(pzs):
            raise ValueError(f"Observer location {p1} falls on NaN / outside raster bounds.")
        
        r_earth_m = 6_378_137.0
        earth_curvature = (r_earth_m) * (7.0 / 6.0)
        curve_drop = (d ** 2) / (2.0 * earth_curvature)
        pzs += obs_height
        horizon_mask = np.zeros_like(azimuths)
        for i, az in enumerate(azimuths):
            az_rad = np.deg2rad(az)
            e = pxs + d * np.sin(az_rad)
            n = pys + d * np.cos(az_rad)
            
            r, c = rasterio.transform.rowcol(self.transform, e, n, op=float)
            
            u = map_coordinates(
                self.elevation,
                [r, c],
                order=1,
                mode="constant",
                cval=np.nan,
            )
            
            if np.all(np.isnan(u)):
                horizon_mask[i] = elev_min
                continue
            
            elev_angles = np.degrees(
                np.arctan2(u - pzs - curve_drop, d)
            )
            horizon_mask[i] = max(elev_min, np.nanmax(elev_angles))
        
        return azimuths, horizon_mask
        
            
            
    def plot_horizon(
        self,
        azimuths: np.ndarray,
        horizon_angles: np.ndarray,
        p1: tuple[float, float] | None = None,
        savefig: str | None = None,
    ):
        """
        Plots the 360-degree terrain horizon mask as both a panoramic skyline
        profile and a polar sky-obstruction diagram.
        """
        fig = plt.figure(figsize=(12, 8))

        ax = fig.add_subplot(1, 1, 1, projection="polar")
        ax.set_theta_zero_location("N")
        ax.set_theta_direction(-1)

        
        theta_rad = np.deg2rad(np.append(azimuths, azimuths[0]))
        r_vals = np.append(horizon_angles, horizon_angles[0])

        ax.plot(theta_rad, r_vals, color="#1f2c78", lw=1.8)
        ax.fill(theta_rad, r_vals, color="#3b4cc0", alpha=0.35)

        coord_str = f" at ({p1[0]:.4f}°E, {p1[1]:.4f}°N)" if p1 else ""
        ax.set_rlabel_position(135)
        ax.set_title(f"Polar Horizon Mask - {coord_str}", fontweight="bold", pad=15)
        ax.grid(True, linestyle=":", alpha=0.4)

        plt.tight_layout()

        if savefig is not None:
            out_path = Path("./figures") / savefig
            out_path.parent.mkdir(parents=True, exist_ok=True)
            fig.savefig(out_path, dpi=300, bbox_inches="tight")

        plt.show()


    def plot_3d(self,
                height_scale: float = 1.0,
                max_dim: int = 600,
                platform_color: str = "#2c303a",
                savefig: str | None = None,
                ):
        
        h = self.elevation
        nrows, ncols = h.shape
        xs, _ = rasterio.transform.xy(self.transform, np.zeros(ncols), np.arange(ncols))
        _, ys = rasterio.transform.xy(self.transform, np.arange(nrows), np.zeros(nrows))
        xs = np.asarray(xs)
        ys = np.asarray(ys)
        
        # downsampling
        step_y = max(1, nrows // max_dim)
        step_x = max(1, ncols // max_dim)
        h_sub = h[::step_y, ::step_x]
        xs_sub = xs[::step_x]
        ys_sub = ys[::step_y]
        
        xx, yy = np.meshgrid(xs_sub, ys_sub)
        
        if CRS.from_user_input(self.crs).is_geographic:
            to_meters = Transformer.from_crs(self.crs, "EPSG:3006", always_xy=True)
            xx, yy = to_meters.transform(xx, yy)
        
        z_min = float(np.nanmin(h_sub))
        z_max = float(np.nanmax(h_sub))
        h_clean = np.nan_to_num(h_sub, nan=z_min)

        
        mesh = pv.StructuredGrid(xx, yy, np.zeros_like(h_clean))
        mesh.point_data['Elevation'] = h_clean.ravel(order='F')
        mesh.point_data["Elevation_Clean"] = h_clean.ravel(order="F")
        mesh.point_data["Valid_Mask"] = np.isfinite(h_sub).astype(float).ravel(order="F")
        mesh = mesh.warp_by_scalar(scalars="Elevation_Clean", factor=height_scale)
        
        clipped = mesh.threshold(value=0.5, scalars="Valid_Mask", all_scalars=True)
        top_surface = clipped.extract_surface()

        z_span_scaled = max((z_max - z_min) * height_scale, 1.0)
        z_base = (z_min * height_scale) - (0.08 * z_span_scaled)
        
        boundary_edges = top_surface.extract_feature_edges(
            boundary_edges=True,
            feature_edges=False,
            manifold_edges=False,
        )
        side_walls = boundary_edges.extrude((0.0, 0.0, -1.0), capping=False)
        side_walls.points[boundary_edges.n_points :, 2] = z_base
        
        bottom_cap = top_surface.copy()
        bottom_cap.points[:, 2] = z_base
        
        # scale bar
        sargs = dict(
            title="Elevation (m)\n",
            vertical=True,
            height=0.45,
            width=0.04,
            position_x=0.88,
            position_y=0.25,
            title_font_size=30,
            label_font_size=28,
            bold=True,
            n_labels=5,
            fmt="%.0f",
            shadow=False
        )
        
        pl = pv.Plotter(lighting=None, window_size=(1920, 1080))        
        pl.add_mesh(top_surface, scalars='Elevation', cmap='viridis', scalar_bar_args=sargs,
                    ambient=0.3, diffuse=0.7, specular=0.1,
                    smooth_shading=True,)

        pl.add_mesh(side_walls, color=platform_color, ambient=0.3, diffuse=0.7, specular=0.1,)
        pl.add_mesh(bottom_cap, color=platform_color, ambient=0.3, diffuse=0.7, specular=0.1,)
        
        sun_light = pv.Light(light_type="scene light")
        sun_light.set_direction_angle(45, -35)
        sun_light.intensity = 0.6
        pl.add_light(sun_light)
        
        pl.view_xy()
        pl.camera.elevation = -35
        pl.reset_camera()
        pl.show()
        if savefig is not None:
            out_path = Path("./figures") / savefig
            out_path.parent.mkdir(parents=True, exist_ok=True)
            pl.screenshot(out_path, transparent_background=True)
    
    
    
