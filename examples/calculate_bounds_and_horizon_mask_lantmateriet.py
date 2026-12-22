from source.Region import Region
import numpy as np


if __name__=="__main__":
    p1 = (12.093201,57.813218)
    rnge = 0.0841
    test = Region.from_bounds(
        west=p1[0] - rnge,
        east=p1[0] + rnge,
        south=p1[1] - rnge,
        north=p1[1] + rnge,
        name="test",
    )
    print("calculating line of sight mask...")
    print("---generating terrain...")
    terrain = test.generate(res=(1,1), demtype="Lantmateriet", stream=True)
    print("---finished generating terrain...")
    az, horizon_angles = terrain.build_horizon_mask(p1, obs_height = 1.7, elev_min=0)
    
    terrain.plot_horizon(az, horizon_angles, p1=p1, savefig="horizon_mask.png")
    terrain.plot_3d(height_scale=4.0, savefig="3d_lantmateriet.png")
