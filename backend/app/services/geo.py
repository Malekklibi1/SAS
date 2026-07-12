from math import asin, cos, radians, sin, sqrt


def haversine_distance_m(lat_a: float, lon_a: float, lat_b: float, lon_b: float) -> float:
    """Return the distance in meters between two GPS points."""

    earth_radius_m = 6_371_000
    d_lat = radians(lat_b - lat_a)
    d_lon = radians(lon_b - lon_a)
    origin_lat = radians(lat_a)
    target_lat = radians(lat_b)

    haversine = sin(d_lat / 2) ** 2 + cos(origin_lat) * cos(target_lat) * sin(d_lon / 2) ** 2
    return 2 * earth_radius_m * asin(sqrt(haversine))

