from source.Region import Region
import numpy as np


if __name__=="__main__":
    test = Region.from_country("sweden")
    
    
    print("calculating sweden dem from COP30...")
    print("---generating terrain...")
    terrain = test.generate(nr_points=2000, demtype="COP30", stream=True, workers=8)
    print("---finished generating terrain...")
    print("Grid shape:", terrain.elevation.shape)

    terrain.plot_3d(height_scale=15.0, savefig="3d_sweden.png")
