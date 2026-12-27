import threading

from django.test import SimpleTestCase

from common import delayed


class DelayedCallTests(SimpleTestCase):
    def test_many_waiting_calls_share_one_thread_and_run_in_order_of_due_time(self):
        ran, done = [], threading.Event()

        def note(name):
            ran.append(name)
            if len(ran) == 3:
                done.set()

        before = threading.active_count()
        for name, seconds in (("c", 0.3), ("a", 0.1), ("b", 0.2)):
            delayed.call_later(seconds, note, name)
        self.assertLessEqual(threading.active_count(), before + 1)
        self.assertTrue(done.wait(5))
        self.assertEqual(ran, ["a", "b", "c"])

    def test_a_failing_call_does_not_stop_the_next_one(self):
        done = threading.Event()
        with self.assertLogs("common.delayed", level="ERROR"):
            delayed.call_later(0.05, lambda: 1 / 0)
            delayed.call_later(0.1, done.set)
            self.assertTrue(done.wait(5))
