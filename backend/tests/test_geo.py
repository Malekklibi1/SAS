from app.services.geo import haversine_distance_m


def test_haversine_accepts_nearby_points_under_30_meters() -> None:
    distance = haversine_distance_m(36.8065, 10.1815, 36.80655, 10.18155)
    assert distance < 30


def test_haversine_rejects_far_points_over_30_meters() -> None:
    distance = haversine_distance_m(36.8065, 10.1815, 36.8075, 10.1815)
    assert distance > 30

