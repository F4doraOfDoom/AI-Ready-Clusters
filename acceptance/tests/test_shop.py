"""Offline contracts for the single-order fixture. No cluster or service imports."""

import unittest
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "stack"))

from shop import approved, workflow


class WorkflowTests(unittest.TestCase):
    def test_platform_and_backend_agree(self):
        self.assertEqual(set(workflow.SERVICES), set(approved.systems))
        for name, service in workflow.SERVICES.items():
            with self.subTest(service=name):
                self.assertEqual(set(service.commands), set(approved.writes.get(name, [])))
                self.assertEqual(bool(service.subscriptions), service.project is not None)

    def test_order_retains_quoted_price(self):
        state = workflow.orders.initial()
        with self.assertRaises(workflow.Conflict):
            workflow.create(state)
        workflow.update_order(state, "catalog.listed", {"price_cents": 900})
        self.assertEqual(workflow.create(state), "order.created")
        workflow.update_order(state, "catalog.listed", {"price_cents": 950})
        self.assertIsNone(workflow.create(state))
        self.assertEqual(workflow.orders.read(state)["price_cents"], 900)

    def test_reservation_retry_republishes_without_charging_stock_twice(self):
        state = workflow.inventory.initial()
        workflow.update_inventory(state, "order.created", {"price_cents": 900})
        starting = state["stock"][workflow.SKU]
        for _ in range(2):
            self.assertEqual(workflow.reserve(state), "stock.reserved")
        self.assertEqual(state["stock"][workflow.SKU], starting - 1)
        workflow.update_inventory(state, "payment.authorized", {})
        with self.assertRaises(workflow.Conflict):
            workflow.release(state)
        workflow.update_inventory(state, "payment.voided", {})
        self.assertEqual(workflow.release(state), "stock.released")
        self.assertIsNone(workflow.release(state))
        self.assertEqual(state["stock"][workflow.SKU], starting)

    def test_authorize_void_and_reauthorize_one_pick(self):
        state = workflow.fulfillment.initial()
        payment = workflow.payments.initial()
        workflow.update_payment(payment, "stock.reserved", {"price_cents": 900})
        workflow.update_pick(state, "stock.reserved", {})
        with self.assertRaises(workflow.Conflict):
            workflow.payments.commands["capture"](payment)
        for command, expected in [
            ("authorize", "pick.ready"),
            ("void", None),
            ("authorize", "pick.ready"),
            ("capture", None),
        ]:
            event = workflow.payments.commands[command](payment)
            self.assertEqual(workflow.update_pick(state, event, {}), expected)
            self.assertIsNone(workflow.payments.commands[command](payment))
        self.assertEqual(state["task_count"], 1)

    def test_dispatch_needs_all_three_inputs_in_any_order(self):
        from itertools import permutations

        for first, second, last in permutations(
            ("pick.ready", "payment.captured", "stock.reserved")
        ):
            state = workflow.delivery.initial()
            for topic in (first, second):
                workflow.update_delivery(state, topic, {})
                with self.assertRaises(workflow.Conflict):
                    workflow.dispatch(state)
            workflow.update_delivery(state, last, {})
            self.assertEqual(workflow.dispatch(state), "delivery.dispatched")
            self.assertIsNone(workflow.dispatch(state))
            workflow.update_delivery(state, "payment.refunded", {})
            self.assertEqual(state["status"], "dispatched")
            self.assertEqual(state["shipment_count"], 1)
