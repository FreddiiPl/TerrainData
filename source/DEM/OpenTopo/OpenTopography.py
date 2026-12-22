from concurrent.futures import ThreadPoolExecutor
import os
from pathlib import Path
from urllib.parse import ParseResult, urlencode, urlunparse

from dotenv import load_dotenv
import numpy as np
import rasterio
from rasterio.enums import Resampling
from rasterio.merge import merge
import requests
from tqdm import tqdm

script_dir = Path(__file__).resolve().parent
load_dotenv(script_dir / "credentials.env")
load_dotenv(script_dir / "../credentials.env")

class OpenTopography:
    
    SCHEME        = "https"
    NETLOCATION   = "portal.opentopography.org"
    BASE          = "API"
    NATIVE_CRS    = "EPSG:4326"
    
    NAME          = {"global": "globaldem", "usgs": "usgsdem"}
    VALID_FORMATS = {"GTiff": "tif", "AAIGrid": "asc", "HFA": "img"}
    
    MAX_TILE_DEG: dict[str, float] = {
        "COP30": 4.0,
        "COP90": 10.0,
        "SRTMGL1": 4.0,
        "SRTMGL3": 10.0,
    }
    
    
    def __init__(self,
                demtype: str,
                south: float,
                north: float,
                west: float,
                east: float,
                outputFormat: str = "GTiff",
                dataserver: str = "global",
                cache_dir: str | Path | None = None,
                api_key: str | None = None,
                ):
        
        if dataserver not in self.NAME:
            raise ValueError(f"Unsupported dataserver '{dataserver}'. Choose from {list(self.NAME)}.")
        if outputFormat not in self.VALID_FORMATS:
            raise ValueError(f"Unsupported outputFormat '{outputFormat}'. Choose from {list(self.VALID_FORMATS)}.")
        
        
        self.south = float(south)
        self.north = float(north)
        self.west = float(west)
        self.east = float(east)

        self.demtype = demtype
        self.outputFormat = outputFormat
        self.dataserver = dataserver
        self.server = f"{self.BASE}/{self.NAME[dataserver]}"
        
        self.api_key = api_key or os.getenv("OpenTopography_API_Key")
        if not self.api_key:
            raise ValueError(
                "OpenTopography API key missing. Set 'OpenTopography_API_Key' in your "
                "environment or credentials.env, or pass `api_key` explicitly."
            )
        
        self.session = requests.Session()
        self.cache_dir = self._init_cache_dir(cache_dir)
    
    
    def _init_cache_dir(self, dir_path: str | Path | None) -> Path:
        if dir_path is None:
            dir_path = os.environ.get("CACHE_DIR", f"./cache_directory/{self.demtype}")
        path = Path(dir_path).expanduser().resolve()
        path.mkdir(parents=True, exist_ok=True)
        return path
    
    
    def _build_url(self, south: float, north: float, west: float, east: float) -> str:
        parameters = {
            "demtype": self.demtype,
            "south": south,
            "north": north,
            "west": west,
            "east": east,
            "outputFormat": self.outputFormat,
            "API_Key": self.api_key,
        }
        components = ParseResult(
            scheme=self.SCHEME,
            netloc=self.NETLOCATION,
            path=self.server,
            params="",
            query=urlencode(parameters),
            fragment="",
        )
        return urlunparse(components)
    
    
    def _tile_filepath(self, south: float, north: float, west: float, east: float) -> Path:
        ext = self.VALID_FORMATS[self.outputFormat]
        filename = f"{self.demtype}_{south:.4f}_{north:.4f}_{west:.4f}_{east:.4f}.{ext}"
        return self.cache_dir / filename

    
    def _plan_tiles(self, max_deg: float | None = None) -> list[tuple[float, float, float, float]]:
        step = max_deg or self.MAX_TILE_DEG.get(self.demtype, 4.0)

        lat_edges = np.arange(self.south, self.north, step)
        if len(lat_edges) == 0 or lat_edges[-1] < self.north:
            lat_edges = np.append(lat_edges, self.north)

        lon_edges = np.arange(self.west, self.east, step)
        if len(lon_edges) == 0 or lon_edges[-1] < self.east:
            lon_edges = np.append(lon_edges, self.east)

        tiles = []
        for i in range(len(lat_edges) - 1):
            for j in range(len(lon_edges) - 1):
                tiles.append(
                    (
                        round(float(lat_edges[i]), 4),
                        round(float(lat_edges[i + 1]), 4),
                        round(float(lon_edges[j]), 4),
                        round(float(lon_edges[j + 1]), 4),
                    )
                )
        return tiles
        
        
    
    def download_tile(self, bbox: tuple[float, float, float, float]) -> Path:
        south, north, west, east = bbox
        filepath = self._tile_filepath(south, north, west, east)

        if filepath.is_file():
            return filepath
        
        url = self._build_url(south, north, west, east)
        tmp_filepath = filepath.with_suffix(f"{filepath.suffix}.tmp")

        try:
            with self.session.get(url, stream=True, timeout=60) as response:
                content_type = response.headers.get("Content-Type", "")
                if "xml" in content_type.lower():
                    raise RuntimeError(response.text)
                response.raise_for_status()
                
                total_bytes = int(response.headers.get("content-length", 0))
                with (
                    tmp_filepath.open("wb") as f,
                    tqdm(
                        total=total_bytes,
                        unit="B",
                        unit_scale=True,
                        unit_divisor=1024,
                        desc=filepath.name,
                        leave=False,
                    ) as pbar,
                ):
                    for chunk in response.iter_content(chunk_size=1024 * 1024):
                        if chunk:
                            f.write(chunk)
                            pbar.update(len(chunk))

            tmp_filepath.replace(filepath)
            return filepath
        
        except Exception as e:
            if tmp_filepath.exists():
                tmp_filepath.unlink()
                
            raise RuntimeError(f"OpenTopography API Error for {bbox}: {e}") from e
    
    def download_parallel(self, workers: int = 4) -> list[Path]:
        tiles = self._plan_tiles()
        print(f"Fetching {len(tiles)} {self.demtype} tile(s) with {workers} workers...")

        with ThreadPoolExecutor(max_workers=workers) as executor:
            filepaths = list(executor.map(self.download_tile, tiles))

        return filepaths
        
    def fetch_window(
        self,
        nr_points: int | None = None,
        res: float | tuple[float, float] | None = None,
        workers: int = 4,
        resampling: Resampling = Resampling.bilinear,
    ) -> tuple[np.ndarray, rasterio.Affine, str]:
        
        filepaths = self.download_parallel(workers=workers)
        bounds_wgs84 = (self.west, self.south, self.east, self.north)

        target_res = res
        if target_res is None and nr_points is not None:
            res_x = (self.east - self.west) / nr_points
            res_y = (self.north - self.south) / nr_points
            target_res = (res_x, res_y)

        mosaic, out_transform = merge(
            filepaths,
            bounds=bounds_wgs84,
            res=target_res,
            nodata=np.nan,
            resampling=resampling,
        )

        elevation = mosaic[0].astype(np.float32)
        return elevation, out_transform, self.NATIVE_CRS
    
    
    def clear_cache(self):
        for file in self.cache_dir.iterdir():
            if file.is_file():
                file.unlink()
  
    
