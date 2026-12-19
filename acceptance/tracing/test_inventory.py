"""Check Inventory decisions with and without platform tracing."""

import sys
import unittest
from unittest.mock import patch

from shop import workflow


class InventoryTracingTests(unittest.TestCase):
    def exercise_reservations(self):
        state = workflow.inventory.initial()
        initial = state["stock"][workflow.SKU]
        with self.assertRaises(workflow.Conflict):
            workflow.reserve(state)
        self.assertEqual(state, workflow.inventory.initial())

        workflow.update_inventory(state, "order.created", {"price_cents": 900})
        for _ in range(2):
            self.assertEqual(workflow.reserve(state), "stock.reserved")
            self.assertEqual(state["stock"][workflow.SKU], initial - 1)
            self.assertEqual(state["status"], "reserved")

    def test_without_api(self):
        with patch.dict(sys.modules, {"opentelemetry": None}):
            self.exercise_reservations()

    def test_with_sdk(self):
        try:
            from opentelemetry.sdk.trace import TracerProvider
        except ModuleNotFoundError as exc:
            if exc.name not in {"opentelemetry", "opentelemetry.sdk"}:
                raise
            self.skipTest("Optional opentelemetry-sdk is absent")

        from opentelemetry import trace
        from opentelemetry.sdk.trace.export import SimpleSpanProcessor
        from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

        provider = TracerProvider(shutdown_on_exit=False)
        self.addCleanup(provider.shutdown)
        exporter = InMemorySpanExporter()
        provider.add_span_processor(SimpleSpanProcessor(exporter))
        tracer = provider.get_tracer(__name__)
        with patch.object(trace, "get_tracer", provider.get_tracer):
            with tracer.start_as_current_span("request") as request:
                self.exercise_reservations()
                spans = exporter.get_finished_spans()

        self.assertEqual(len(spans), 3)
        for span, outcome in zip(spans, ("conflict", "reserved", "replay")):
            self.assertEqual(span.name, "inventory.reserve")
            self.assertEqual(span.parent, request.get_span_context())
            self.assertEqual(dict(span.attributes), {"inventory.outcome": outcome})
            self.assertFalse(span.events)
