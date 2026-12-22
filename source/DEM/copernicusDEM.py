from pathlib import Path
from source.DEM.OpenTopo.OpenTopography import OpenTopography


class copernicusDEM(OpenTopography):

    VALID_DEMTYPES = {"COP30", "COP90"}

    def __init__(
        self,
        south: float,
        north: float,
        west: float,
        east: float,
        demtype: str = "COP30",
        cache_dir: str | Path | None = None,
        api_key: str | None = None,
    ):  
        
        if demtype not in self.VALID_DEMTYPES:
            raise ValueError(
                f"'{demtype}' is not valid. Supported types: {self.VALID_DEMTYPES}"
            )

        super().__init__(
            demtype=demtype,
            south=south,
            north=north,
            west=west,
            east=east,
            outputFormat="GTiff",
            dataserver="global",
            cache_dir=cache_dir,
            api_key=api_key,
        )
