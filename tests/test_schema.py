import unittest

from ml.schema import FEATURES, features_from_payload, topics_for
from ml.train_model import split_by_session


class SchemaTests(unittest.TestCase):
    def test_features_are_returned_in_model_order(self):
        payload = {"light_level": 120, "hum": 55, "temp": 27.5}
        self.assertEqual(features_from_payload(payload), [27.5, 55.0, 120.0])
        self.assertEqual(FEATURES, ("temp", "hum", "light_level"))

    def test_rejects_missing_or_non_finite_sensor_values(self):
        with self.assertRaises(ValueError):
            features_from_payload({"temp": 27, "hum": 55})
        with self.assertRaises(ValueError):
            features_from_payload({
                "temp": float("nan"),
                "hum": 55,
                "light_level": 120,
            })
        with self.assertRaises(ValueError):
            features_from_payload({
                "temp": 27,
                "hum": 55,
                "light_level": 4096,
            })

    def test_team_id_cannot_inject_mqtt_topic_segments(self):
        self.assertEqual(
            topics_for("team-8")["data"],
            "sic8/team-8/doll/data",
        )
        with self.assertRaises(ValueError):
            topics_for("team/other")

    def test_train_test_split_keeps_collection_sessions_separate(self):
        labels = []
        groups = []
        features = []
        for label_index, label in enumerate(("COOL", "COMFORTABLE", "WARM")):
            for session_number in range(4):
                session_id = "{}-{}".format(label, session_number)
                for sample_number in range(3):
                    labels.append(label)
                    groups.append(session_id)
                    features.append([
                        float(label_index * 10 + session_number),
                        float(sample_number),
                        100.0,
                    ])

        x_train, x_test, y_train, y_test = split_by_session(
            features, labels, groups
        )
        self.assertTrue(set(y_train) == set(y_test) == {"COOL", "COMFORTABLE", "WARM"})

        session_by_features = {
            tuple(row): group for row, group in zip(features, groups)
        }
        train_sessions = {session_by_features[tuple(row)] for row in x_train}
        test_sessions = {session_by_features[tuple(row)] for row in x_test}
        self.assertFalse(train_sessions & test_sessions)


if __name__ == "__main__":
    unittest.main()
