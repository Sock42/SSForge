import numpy as np, trimesh
def lip_prism(path):
    # cross-section (x,y): lower block, lip at y=3 from x=8..10, wall from (10,3) up-left to (4,7)
    P = np.array([[0,0],[8,0],[8,3],[10,3],[4,7],[0,7]], float)
    n = len(P); H = 8.0
    V = np.vstack([np.c_[P, np.zeros(n)], np.c_[P, np.full(n, H)]])
    # side quads as two triangles, consistent outward winding
    F = []
    for i in range(n):
        a, b = i, (i+1) % n
        F += [[a, b, b+n], [a, b+n, a+n]]
    # end caps by fan from a convex-safe ear: manual triangulation of the hexagon
    cap = [[0,1,2],[0,2,3],[0,3,4],[0,4,5]]
    F += [[c, b, a] for a, b, c in cap]                    # z=0 cap, facing -z
    F += [[a+n, b+n, c+n] for a, b, c in cap]              # z=H cap, facing +z
    m = trimesh.Trimesh(V, np.array(F), process=True)
    trimesh.repair.fix_normals(m)
    m.export(path)
    return path
if __name__ == "__main__":
    lip_prism("/tmp/lip.stl")
