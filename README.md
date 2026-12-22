# TerrainData
Program for generating terrain data from Digital Elevation Maps (DEMs).
The main product of this project is the Terrain class model, with the
Region class as the "facilitator" for calling the fetch from available/selected
DEM sources (currently):

- Lantmäteriet
- Copernicus DEM 30m and 90m

and generating the Terrain model from the downloaded source files (tiles).

Note: You will need to have your own authentication tokens available inside a credentials file.

credentials.env:
```
OpenTopography_API_Key=...
lantmateriet_username=...
lantmateriet_password=...
```

## Installation

```bash
git clone https://github.com
cd TerrainData
pip install -r requirements.txt
```

## Region bounds

There are currently two methods of generating the bounding box for the height model.
These two options are custom bounds:
```
p1 = (12.093201,57.813218)
rnge = 0.0841
test = Region.from_bounds(
    west=p1[0] - rnge,
    east=p1[0] + rnge,
    south=p1[1] - rnge,
    north=p1[1] + rnge,
    name="test",
)
terrain = test.generate(res=(1,1), demtype="Lantmateriet", stream=True)
terrain.plot_3d(height_scale=4.0, savefig="3d_lantmateriet.png")
```

<img width="5120" height="2764" alt="image" src="https://github.com/user-attachments/assets/7b1c67e2-7654-4bdf-afbe-613accdc4464" />

and country boundscustom bounds:
```
test = Region.from_country("sweden")
terrain = test.generate(nr_points=2000, demtype="COP30", stream=True, workers=8)
terrain.plot_3d(height_scale=15.0, savefig="3d_sweden.png")
```

<img width="5120" height="2764" alt="image" src="https://github.com/user-attachments/assets/f8411d72-82d5-4717-8850-4992ef3b3f79" />

## Horizon Elevation mask

From the resulting terrain class object, one can so-far generate a horizon elevation mask, given the bounds generated and given a point p:

```
az, horizon_angles = terrain.build_horizon_mask(p1, obs_height = 1.7, elev_min=0)
terrain.plot_horizon(az, horizon_angles, p1=p1, savefig="horizon_mask.png")
```

<img width="2306" height="2352" alt="image" src="https://github.com/user-attachments/assets/48a99f47-8751-4aea-9f45-2d8e829020cd" />


## To be continued

More to come! If you stumble upon this and have ideas for improvement, do not hesitate to suggest them! I am a rookie with this type of stuff!
