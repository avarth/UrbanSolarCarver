"""Meshes, outlines and floors: read, sampled, cleaned and written.

- io.py: read and write mesh files, and read the inputs of preprocessing.
- outlines.py: read outlines from DXF and OBJ files, and the faces of DXF files.
- sites.py: make the maximum volume from the outlines of the sites.
- surface_sampling.py: place the test points on the test surfaces.
- meshing.py: turn the kept voxels into the output mesh.
- floor_plates.py: turn the envelope into floors.
"""
