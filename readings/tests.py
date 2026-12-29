import json

from django.core import mail
from django.test import TestCase, override_settings

from .models import Alert, Prediction, SensorReading
from .services import create_reading


def add(value, **extra):
    return create_reading({"source": "line", "metric": "temperature", "value": value, **extra})


@override_settings(ANOMALY_MIN_SAMPLES=100, ALERT_RECIPIENT_EMAIL="", PROCESS_TOKEN="test-token")
class ReadingTests(TestCase):
    def test_first_readings_are_never_flagged(self):
        _, prediction = add(500)
        self.assertFalse(prediction.is_anomaly)

    def test_spike_is_flagged_and_recorded_without_email(self):
        for value in (70, 71, 72, 71, 70):
            add(value)
        _, prediction = add(120)
        self.assertTrue(prediction.is_anomaly)
        self.assertEqual(Alert.objects.get().status, Alert.STATUS_SKIPPED)
        self.assertEqual(mail.outbox, [])

    @override_settings(ALERT_RECIPIENT_EMAIL="ops@example.com")
    def test_spike_sends_one_email(self):
        for value in (70, 71, 72, 71, 70, 120):
            add(value)
        self.assertEqual(len(mail.outbox), 1)
        self.assertEqual(Alert.objects.get().status, Alert.STATUS_SENT)

    @override_settings(ANOMALY_MIN_SAMPLES=12)
    def test_isolation_forest_is_used_with_enough_readings(self):
        for index in range(30):
            add(70 + index % 3)
        _, prediction = add(200)
        self.assertEqual(prediction.model_name, "isolation_forest")
        self.assertTrue(prediction.is_anomaly)

    def test_api_creates_and_rejects_readings(self):
        good = self.client.post("/api/readings/", json.dumps({"value": 72}), "application/json")
        bad = self.client.post("/api/readings/", json.dumps({"value": "hot"}), "application/json")
        self.assertEqual((good.status_code, bad.status_code), (201, 400))
        self.assertEqual(SensorReading.objects.count(), 1)

    def test_processing_requires_the_token(self):
        SensorReading.objects.create(source="line", metric="temperature", value=70)
        url = "/api/process-pending/"
        self.assertEqual(self.client.post(url).status_code, 403)
        response = self.client.post(url, headers={"X-Process-Token": "test-token"})
        self.assertEqual(response.json()["processed"], 1)
        self.assertEqual(Prediction.objects.count(), 1)
