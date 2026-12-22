from pathlib import Path
from pyproj import Transformer
from rasterio.enums import Resampling
from rasterio.merge import merge
from tqdm import tqdm
from concurrent.futures import ThreadPoolExecutor
import polars as pl
import numpy as np
import os
import requests
import base64
import rasterio

script_dir = Path(__file__).resolve().parent
credentials_path = script_dir / "credentials.env"

class Lantmateriet:
    
    URL = "https://api.lantmateriet.se/stac-hojd/v1"
    NATIVE_CRS = "EPSG:3006"
    
    def __init__(
        self,
        south: float | None = None,
        north: float | None = None,
        west:  float | None = None,
        east:  float | None = None,
        cache_dir: str | Path | None = None,
    ):
        
        self.south = south
        self.north = north
        self.west = west
        self.east = east
        
        self.username = os.getenv("lantmateriet_username")
        self.password = os.getenv("lantmateriet_password")
        
        if not self.username or not self.password:
            raise ValueError(
                "Lantmäteriet credentials missing. Set 'lantmateriet_username' and "
                "'lantmateriet_password' environment variables."
            )
        
        self.session = requests.Session()
        self.session.auth = (self.username, self.password)
        
        # Pre-encode Basic Auth header for GDAL / rasterio HTTP Range requests
        token = base64.b64encode(
            f"{self.username}:{self.password}".encode("utf-8")
        ).decode("ascii")
        
        self.gdal_env = {
            "GDAL_HTTP_HEADERS": f"Authorization: Basic {token}",
            "GDAL_DISABLE_READDIR_ON_OPEN": "EMPTY_DIR",
            "CPL_VSIL_CURL_ALLOWED_EXTENSIONS": ".tif,.tiff",
            "GDAL_HTTP_MERGE_CONSECUTIVE_RANGES": "YES",
            "GDAL_HTTP_MULTIPLEX": "YES",
            "VSI_CACHE": "TRUE",
            "VSI_CACHE_SIZE": "50000000",
        }
        
        self.cache_dir = self._init_cache_dir(cache_dir)
    
    
    def _init_cache_dir(self, dir_path: str | Path | None) -> Path:
        if dir_path is None:
            dir_path = os.environ.get("CACHE_DIR", "./cache_directory/Lantmateriet")
        
        path = Path(dir_path).expanduser().resolve()
        path.mkdir(parents=True, exist_ok=True)
        return path
    
    
    def collections(self) -> pl.DataFrame:
        r = self.session.get(f"{self.URL}/collections", timeout=30)
        r.raise_for_status()
        data = r.json()
        return pl.from_dicts(data.get("collections", []))
    
    
    def search(self, collection: str = "dtm-cog", limit: int = 100) -> pl.DataFrame:
        if None in (self.west, self.south, self.east, self.north):
            raise ValueError("Bounding box (west, south, east, north) must be set.")
        
        payload = {
            "collections": [collection],
            "bbox": [self.west, self.south, self.east, self.north],
            "limit": limit,
        }
        
        records = []
        next_url: str | None = f"{self.URL}/search"
        next_method = "POST"
        next_body: dict | None = payload
        
        while next_url:
            if next_method == "POST":
                r = self.session.post(next_url, json=next_body, timeout=30)
            else:
                r = self.session.get(next_url, timeout=30)
                
            r.raise_for_status()
            
            data = r.json()
            for feature in data.get("features", []):
                records.append(
                    {
                        "id": feature["id"],
                        "collection": feature["collection"],
                        "bbox": feature.get("bbox"),
                        "datetime": feature.get("properties", {}).get("datetime"),
                        "href": feature["assets"]["data"]["href"],
                    }
                )
                
            next_link = next(
                (link for link in data.get("links", []) if link.get("rel") == "next"),
                None,
            )
            
            if next_link:
                next_url = next_link["href"]
                next_method = next_link.get("method", "GET").upper()
                next_body = next_link.get("body") if next_method == "POST" else None
            else:
                next_url = None
        
        if not records:
            return pl.DataFrame(
                schema={
                    "id": pl.Utf8,
                    "collection": pl.Utf8,
                    "bbox": pl.List(pl.Float64),
                    "datetime": pl.Utf8,
                    "href": pl.Utf8,
                }
            )
        
        return pl.DataFrame(records)
    
    def _wgs84_to_sweref99_bounds(self) -> tuple[float, float, float, float]:
        transformer = Transformer.from_crs(
            "EPSG:4326", self.NATIVE_CRS, always_xy=True
        )
        
        xs, ys = transformer.transform(
            [self.west, self.east, self.east, self.west],
            [self.south, self.south, self.north, self.north],
        )
        
        return (min(xs), min(ys), max(xs), max(ys))
    
    
    def fetch_window(self,
                    nr_points: int | None = None,
                    res: float | tuple[float, float] | None = None,
                    collection: str = "dtm-cog",
                    resampling: Resampling = Resampling.bilinear
                ) -> tuple[np.ndarray, rasterio.Affine, str]:
        
        df = self.search(collection=collection)
        if df.is_empty():
            raise RuntimeError(
                f"No elevation tiles found in '{collection}' for bbox "
                f"[{self.west}, {self.south}, {self.east}, {self.north}]."
            )
        
        urls = df["href"].to_list()

        bounds_3006 = self._wgs84_to_sweref99_bounds()
        
        target_res = res
        if target_res is None and nr_points is not None:
            minx, miny, maxx, maxy = bounds_3006
            res_x = (maxx - minx) / nr_points
            res_y = (maxy - miny) / nr_points
            target_res = (res_x, res_y)
        
        
        with rasterio.Env(**self.gdal_env):
            mosaic, out_transform = merge(
                urls,
                bounds=bounds_3006,
                res=target_res,
                nodata=np.nan,
                resampling=resampling,
            )
        
        elevation = mosaic[0].astype(np.float32)
        return elevation, out_transform, self.NATIVE_CRS

    
    def download_tile(self, row: dict) -> Path:
        url = row["href"]
        
        filename = Path(url).name
        filepath = self.cache_dir / filename

        if filepath.exists():
            return filepath
        
        tmp_filepath = filepath.with_suffix(f"{filepath.suffix}.tmp")
        
        try:
            with self.session.get(url, stream=True, timeout=60) as r:
                r.raise_for_status()
                total_bytes = int(r.headers.get("content-length", 0))

                with (
                    open(tmp_filepath, "wb") as f,
                    tqdm(
                        total=total_bytes,
                        unit="B",
                        unit_scale=True,
                        unit_divisor=1024,
                        desc=filename,
                        leave=False,
                    ) as pbar,
                ):
                    for chunk in r.iter_content(chunk_size=1024 * 1024):
                        if chunk:
                            f.write(chunk)
                            pbar.update(len(chunk))
                
            tmp_filepath.replace(filepath)
            
        except Exception:
            if tmp_filepath.exists():
                tmp_filepath.unlink()
            raise

        return filepath

    
    def download_parallel(
        self, workers: int = 4, collection: str = "dtm-cog"
        ) -> list[Path]:
        
        df = self.search(collection=collection)
        if df.is_empty():
            return []
        
        print(f"Downloading {df.height} tiles with {workers} workers...")
        with ThreadPoolExecutor(max_workers=workers) as executor:
            filepaths = list(
                executor.map(self.download_tile, df.iter_rows(named=True))
            )

        return filepaths

