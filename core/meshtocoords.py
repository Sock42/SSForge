from typing import List, TextIO


def get_coords_from_obj(obj: TextIO) -> List[List[List[float]]]:

    vertices = []
    faces = []

    while line := obj.readline():
        if line[0] == "v" and line[1] == " ":
            stripped_line = line.rstrip()
            temp_vertice = stripped_line.split(" ")
            del temp_vertice[0]

            for i in range(3):
                temp_vertice[i] = float(temp_vertice[i])

            vertices.append(temp_vertice)

        elif line[0] == "f":
            stripped_line = line.rstrip()
            temp_face = stripped_line.split(" ")
            del temp_face[0]

            for i in range(3):
                temp_face[i] = vertices[int(temp_face[i].split("/")[0]) - 1]
                faces.append(temp_face)

    return faces
