#version 430
// BT fields are unpadded, with the last spatial coordinate contiguous.
layout(local_size_x = 64) in;
layout(std430, binding = 0) buffer Solution { double u[]; };
layout(std430, binding = 1) readonly buffer Forcing { double forcing[]; };
layout(std430, binding = 2) buffer RightHandSide { double rhs[]; };
uniform ivec3 grid;
uniform int first;
uniform double dt;

const double C1 = 1.4LF, C2 = 0.4LF, VISCOSITY = 0.1LF;
const double CON43 = 4.0LF / 3.0LF;
const double C1C5 = C1 * 1.4LF;
const double HEAT = C1C5 * VISCOSITY;

int point_index(ivec3 p) {
    return (p.x * grid.y + p.y) * grid.z + p.z;
}

double diffusion(int axis) {
    return axis == 2 ? 1.0LF : 0.75LF;
}
