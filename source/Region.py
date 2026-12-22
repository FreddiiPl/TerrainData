from pathlib import Path

import geopandas as gpd
import numpy as np
import rasterio

from rasterio.enums import Resampling
from rasterio.features import geometry_mask
from rasterio.merge import merge

from shapely.geometry import box

from source.DEM.copernicusDEM import copernicusDEM
from source.DEM.Lantmateriet import Lantmateriet
from source.Terrain import Terrain


class Region:

    DATA_PATH = (
        Path(__file__).resolve().parent /
        "Files/CNTR_RG_01M_2024_4326.gpkg"
    )

    def __init__(self, geometry, name: str = "Custom Region"):
        self.name = name
        if isinstance(geometry, gpd.GeoSeries):
            self.geometry = gpd.GeoDataFrame(
                geometry=geometry,
                crs=geometry.crs
            )
        elif isinstance(geometry, gpd.GeoDataFrame):
            self.geometry = geometry
        else:
            raise TypeError(
                "geometry must be GeoSeries or GeoDataFrame"
            )


    @classmethod
    def from_country(cls, country: str):
        gdf = gpd.read_file(cls.DATA_PATH)
        match = gdf[gdf["NAME_ENGL"].str.lower() == country.lower()]
        if match.empty:
            raise ValueError(
                f"Unknown country '{country}'"
            )
        return cls(match, name=country.title())
    
    @classmethod
    def from_bounds(
        cls,
        west: float,
        east: float,
        south: float,
        north: float,
        crs: str="EPSG:4326",
        name: str = "Bounding Box",
    ):
        bbox = gpd.GeoDataFrame(
            geometry=[box(west,south,east,north)],
            crs=crs
        )
        return cls(bbox, name=name)
    

    @classmethod
    def from_geometry(cls,geometry,crs: str ="EPSG:4326", name: str = "Custom Geometry"
    ):
        gdf = gpd.GeoDataFrame(geometry=[geometry],crs=crs)
        return cls(gdf, name=name)


    @property
    def bounds(self):
        return self.geometry.total_bounds

    def _apply_polygon_mask(
        self, elevation: np.ndarray, transform: rasterio.Affine, crs: str
        ) -> np.ndarray:
        
        region_proj = self.geometry.to_crs(crs)
        geom_union = region_proj.union_all()
        
        if geom_union.equals(box(*geom_union.bounds)):
            return elevation

        
        outside_mask = geometry_mask(
            geometries=region_proj.geometry,
            out_shape=elevation.shape,
            transform=transform,
            invert=False,
        )
        
        masked_elevation = elevation.astype(np.float32, copy=True)
        masked_elevation[outside_mask] = np.nan
        return masked_elevation
    
    
    def generate(
        self, 
        nr_points: int = 500, demtype: str = "Lantmateriet", 
        res: tuple[float, float] | None = None,
        workers: int = 4, stream: bool = True
        ) -> Terrain:
        
        minx, miny, maxx, maxy = self.geometry.to_crs("EPSG:4326").total_bounds
        match demtype:
            case "Lantmateriet":
                topo = Lantmateriet(
                    south=miny, north=maxy, west=minx, east=maxx
                )
                
                if stream:
                    elevation, transform, crs = topo.fetch_window(nr_points=nr_points, res=res)
                else:
                    filepaths = topo.download_parallel(workers=workers)
                    elevation, transform, crs = self._merge_local_files(
                        filepaths, nr_points=nr_points
                    )
            
            case "COP30" | "COP90":
                topo = copernicusDEM(
                    demtype=demtype, south=miny, north=maxy, west=minx, east=maxx
                )
                
                elevation, transform, crs = topo.fetch_window(
                    nr_points=nr_points, workers=workers
                )

            case _:
                raise ValueError(f"Unsupported demtype: '{demtype}'")

        elevation = self._apply_polygon_mask(elevation, transform, crs)
        
        return Terrain(
            elevation=elevation,
            transform=transform,
            crs=crs,
            region=self.geometry,
            title=f"{self.name} ({demtype})",
        )
    
    def _merge_local_files(
        self, filepaths: list[Path], nr_points: int
    ) -> tuple[np.ndarray, rasterio.Affine, str]:
        with rasterio.open(filepaths[0]) as src:
            tile_crs = src.crs.to_string()
        
        b_minx, b_miny, b_maxx, b_maxy = self.geometry.to_crs(tile_crs).total_bounds
        res_x = (b_maxx - b_minx) / nr_points
        res_y = (b_maxy - b_miny) / nr_points
    
        mosaic, out_transform = merge(
            filepaths,
            bounds=(b_minx, b_miny, b_maxx, b_maxy),
            res=(res_x, res_y),
            resampling=Resampling.bilinear,
        )
        return mosaic[0].astype(np.float32), out_transform, tile_crs
