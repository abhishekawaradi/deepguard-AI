from statistics import mean, pstdev


def analyze_temporal_predictions(frame_results):
    valid = [
        item
        for item in frame_results
        if isinstance(
            item.get("fake_probability"),
            (int, float),
        )
    ]

    if not valid:
        return {
            "status": "NO_PREDICTIONS",
            "frame_count": 0,
            "mean_fake_probability": None,
            "median_fake_probability": None,
            "minimum_fake_probability": None,
            "maximum_fake_probability": None,
            "standard_deviation": None,
            "prediction_change_count": 0,
        }

    probabilities = [
        float(item["fake_probability"])
        for item in valid
    ]

    changes = []

    for previous, current in zip(
        probabilities,
        probabilities[1:],
    ):
        changes.append(
            abs(current - previous)
        )

    return {
        "status": "AVAILABLE",
        "frame_count": len(probabilities),
        "mean_fake_probability": round(
            mean(probabilities),
            6,
        ),
        "median_fake_probability": round(
            sorted(probabilities)[
                len(probabilities) // 2
            ],
            6,
        ),
        "minimum_fake_probability": round(
            min(probabilities),
            6,
        ),
        "maximum_fake_probability": round(
            max(probabilities),
            6,
        ),
        "standard_deviation": round(
            pstdev(probabilities)
            if len(probabilities) > 1
            else 0.0,
            6,
        ),
        "prediction_change_count": sum(
            1
            for change in changes
            if change >= 0.15
        ),
        "mean_adjacent_probability_change": round(
            mean(changes)
            if changes
            else 0.0,
            6,
        ),
    }
