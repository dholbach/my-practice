"""
Tests for Focus Queue views (P-050 phase 3).
"""

from datetime import timedelta

from django.contrib.auth.models import User
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from ..models import PracticeTodo
from ..tests.test_helpers import create_test_practice, link_user_to_practice
from ..views.focus_queue_views import FOCUS_QUEUE_PAGE_SIZE
from .test_helpers import login_to_practice


class FocusQueueViewTest(TestCase):
    def setUp(self):
        self.practice = create_test_practice(slug="focus-queue-1")
        self.user = User.objects.create_user(username="fquser", password="testpass123")
        link_user_to_practice(self.user, self.practice)
        self.tc = login_to_practice(self.user, self.practice)

    def test_get_renders(self):
        response = self.tc.get(reverse("focus_queue"))
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "my_practice/focus_queue.html")

    def test_shows_manual_and_materialized_tasks(self):
        PracticeTodo.objects.create(
            practice=self.practice, title="Manual task", task_type=PracticeTodo.TaskType.MANUAL
        )
        PracticeTodo.objects.create(
            practice=self.practice,
            title="XX-1",
            task_type=PracticeTodo.TaskType.MISSING_SESSION_LOG,
        )
        response = self.tc.get(reverse("focus_queue"))
        titles = [t.title for t in response.context["tasks"]]
        self.assertIn("Manual task", titles)
        self.assertIn("XX-1", titles)

    def test_excludes_completed(self):
        done = PracticeTodo.objects.create(practice=self.practice, title="Done")
        done.mark_completed()
        response = self.tc.get(reverse("focus_queue"))
        titles = [t.title for t in response.context["tasks"]]
        self.assertNotIn("Done", titles)

    def test_excludes_snoozed(self):
        PracticeTodo.objects.create(
            practice=self.practice,
            title="Snoozed",
            snoozed_until=timezone.localdate() + timedelta(days=1),
        )
        response = self.tc.get(reverse("focus_queue"))
        titles = [t.title for t in response.context["tasks"]]
        self.assertNotIn("Snoozed", titles)

    def test_includes_task_snoozed_in_the_past(self):
        PracticeTodo.objects.create(
            practice=self.practice,
            title="Past snooze",
            snoozed_until=timezone.localdate() - timedelta(days=1),
        )
        response = self.tc.get(reverse("focus_queue"))
        titles = [t.title for t in response.context["tasks"]]
        self.assertIn("Past snooze", titles)

    def test_ordered_by_priority_then_age(self):
        PracticeTodo.objects.create(practice=self.practice, title="Low", priority="low")
        PracticeTodo.objects.create(practice=self.practice, title="Urgent", priority="urgent")
        PracticeTodo.objects.create(practice=self.practice, title="Medium", priority="medium")
        response = self.tc.get(reverse("focus_queue"))
        titles = [t.title for t in response.context["tasks"]]
        self.assertEqual(titles, ["Urgent", "Medium", "Low"])

    def test_due_today_outranks_priority(self):
        PracticeTodo.objects.create(practice=self.practice, title="Urgent", priority="urgent")
        PracticeTodo.objects.create(
            practice=self.practice,
            title="Due today",
            priority="low",
            due_date=timezone.localdate(),
        )
        response = self.tc.get(reverse("focus_queue"))
        titles = [t.title for t in response.context["tasks"]]
        self.assertEqual(titles, ["Due today", "Urgent"])

    def test_overdue_also_outranks_priority(self):
        PracticeTodo.objects.create(practice=self.practice, title="Urgent", priority="urgent")
        PracticeTodo.objects.create(
            practice=self.practice,
            title="Overdue",
            priority="low",
            due_date=timezone.localdate() - timedelta(days=1),
        )
        response = self.tc.get(reverse("focus_queue"))
        titles = [t.title for t in response.context["tasks"]]
        self.assertEqual(titles, ["Overdue", "Urgent"])

    def test_due_in_future_does_not_outrank_priority(self):
        PracticeTodo.objects.create(practice=self.practice, title="Urgent", priority="urgent")
        PracticeTodo.objects.create(
            practice=self.practice,
            title="Due next week",
            priority="low",
            due_date=timezone.localdate() + timedelta(days=7),
        )
        response = self.tc.get(reverse("focus_queue"))
        titles = [t.title for t in response.context["tasks"]]
        self.assertEqual(titles, ["Urgent", "Due next week"])

    def test_filter_by_type(self):
        PracticeTodo.objects.create(
            practice=self.practice, title="Manual", task_type=PracticeTodo.TaskType.MANUAL
        )
        PracticeTodo.objects.create(
            practice=self.practice,
            title="XX-1",
            task_type=PracticeTodo.TaskType.MISSING_SESSION_LOG,
        )
        response = self.tc.get(reverse("focus_queue") + "?type=missing_session_log")
        titles = [t.title for t in response.context["tasks"]]
        self.assertEqual(titles, ["XX-1"])

    def test_task_type_counts_unaffected_by_active_filter(self):
        PracticeTodo.objects.create(
            practice=self.practice, title="Manual", task_type=PracticeTodo.TaskType.MANUAL
        )
        PracticeTodo.objects.create(
            practice=self.practice,
            title="XX-1",
            task_type=PracticeTodo.TaskType.MISSING_SESSION_LOG,
        )
        PracticeTodo.objects.create(
            practice=self.practice,
            title="YY-2",
            task_type=PracticeTodo.TaskType.MISSING_SESSION_LOG,
        )
        response = self.tc.get(reverse("focus_queue") + "?type=manual")
        counts = {value: count for value, _, count in response.context["task_types_with_counts"]}
        self.assertEqual(counts["manual"], 1)
        self.assertEqual(counts["missing_session_log"], 2)

    def test_filter_by_type_empty_shows_all(self):
        PracticeTodo.objects.create(
            practice=self.practice, title="Manual", task_type=PracticeTodo.TaskType.MANUAL
        )
        PracticeTodo.objects.create(
            practice=self.practice,
            title="XX-1",
            task_type=PracticeTodo.TaskType.MISSING_SESSION_LOG,
        )
        response = self.tc.get(reverse("focus_queue"))
        titles = [t.title for t in response.context["tasks"]]
        self.assertEqual(set(titles), {"Manual", "XX-1"})

    def test_snoozed_count_respects_type_filter(self):
        PracticeTodo.objects.create(
            practice=self.practice,
            title="Snoozed manual",
            task_type=PracticeTodo.TaskType.MANUAL,
            snoozed_until=timezone.localdate() + timedelta(days=1),
        )
        PracticeTodo.objects.create(
            practice=self.practice,
            title="Snoozed invoice",
            task_type=PracticeTodo.TaskType.INVOICE_UNPAID,
            snoozed_until=timezone.localdate() + timedelta(days=1),
        )
        response = self.tc.get(reverse("focus_queue") + "?type=manual")
        self.assertEqual(response.context["snoozed_count"], 1)

    def test_snoozed_count_in_context(self):
        PracticeTodo.objects.create(
            practice=self.practice,
            title="Snoozed",
            snoozed_until=timezone.localdate() + timedelta(days=1),
        )
        response = self.tc.get(reverse("focus_queue"))
        self.assertEqual(response.context["snoozed_count"], 1)


class FocusQueueCompleteTest(TestCase):
    def setUp(self):
        self.practice = create_test_practice(slug="focus-queue-2")
        self.user = User.objects.create_user(username="fquser2", password="testpass123")
        link_user_to_practice(self.user, self.practice)
        self.tc = login_to_practice(self.user, self.practice)
        self.task = PracticeTodo.objects.create(practice=self.practice, title="To complete")

    def test_post_marks_completed(self):
        response = self.tc.post(reverse("focus_queue_complete", args=[self.task.pk]))
        self.assertEqual(response.status_code, 302)
        self.task.refresh_from_db()
        self.assertTrue(self.task.is_completed)

    def test_partial_returns_row_partial(self):
        response = self.tc.post(
            reverse("focus_queue_complete", args=[self.task.pk]), HTTP_X_PARTIAL="1"
        )
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "includes/focus_queue_row.html")

    def test_partial_completed_row_stays_visible_and_checked(self):
        """
        The completed row swaps in place (not the whole queue) so an
        accidental click can be undone immediately — see docstring on
        focus_queue_toggle_complete.
        """
        response = self.tc.post(
            reverse("focus_queue_complete", args=[self.task.pk]), HTTP_X_PARTIAL="1"
        )
        self.assertEqual(response.context["task"], self.task)
        self.assertTrue(response.context["task"].is_completed)
        self.assertIn(b"checked", response.content)
        self.assertIn(b"completed", response.content)

    def test_post_toggles_back_to_incomplete(self):
        self.tc.post(reverse("focus_queue_complete", args=[self.task.pk]))
        self.task.refresh_from_db()
        self.assertTrue(self.task.is_completed)

        response = self.tc.post(reverse("focus_queue_complete", args=[self.task.pk]))
        self.assertEqual(response.status_code, 302)
        self.task.refresh_from_db()
        self.assertFalse(self.task.is_completed)

    def test_partial_partial_carries_type_filter_from_query_string(self):
        response = self.tc.post(
            reverse("focus_queue_complete", args=[self.task.pk]) + "?type=invoice_unpaid",
            HTTP_X_PARTIAL="1",
        )
        self.assertIn(b"type=invoice_unpaid", response.content)

    def test_get_not_allowed(self):
        response = self.tc.get(reverse("focus_queue_complete", args=[self.task.pk]))
        self.assertEqual(response.status_code, 405)

    def test_cross_practice_404(self):
        other_practice = create_test_practice(slug="focus-queue-other")
        other_task = PracticeTodo.objects.create(practice=other_practice, title="Other")
        response = self.tc.post(reverse("focus_queue_complete", args=[other_task.pk]))
        self.assertEqual(response.status_code, 404)


class FocusQueueSnoozeTest(TestCase):
    def setUp(self):
        self.practice = create_test_practice(slug="focus-queue-3")
        self.user = User.objects.create_user(username="fquser3", password="testpass123")
        link_user_to_practice(self.user, self.practice)
        self.tc = login_to_practice(self.user, self.practice)
        self.task = PracticeTodo.objects.create(practice=self.practice, title="To snooze")

    def test_snooze_one_day(self):
        self.tc.post(reverse("focus_queue_snooze", args=[self.task.pk]), {"days": "1"})
        self.task.refresh_from_db()
        self.assertEqual(self.task.snoozed_until, timezone.localdate() + timedelta(days=1))

    def test_snooze_one_week(self):
        self.tc.post(reverse("focus_queue_snooze", args=[self.task.pk]), {"days": "7"})
        self.task.refresh_from_db()
        self.assertEqual(self.task.snoozed_until, timezone.localdate() + timedelta(days=7))

    def test_invalid_days_defaults_to_one(self):
        self.tc.post(reverse("focus_queue_snooze", args=[self.task.pk]), {"days": "bogus"})
        self.task.refresh_from_db()
        self.assertEqual(self.task.snoozed_until, timezone.localdate() + timedelta(days=1))

    def test_snoozed_task_disappears_from_queue(self):
        self.tc.post(reverse("focus_queue_snooze", args=[self.task.pk]), {"days": "3"})
        response = self.tc.get(reverse("focus_queue"))
        titles = [t.title for t in response.context["tasks"]]
        self.assertNotIn("To snooze", titles)


class FocusQueueSetDueTodayTest(TestCase):
    def setUp(self):
        self.practice = create_test_practice(slug="focus-queue-4")
        self.user = User.objects.create_user(username="fquser4", password="testpass123")
        link_user_to_practice(self.user, self.practice)
        self.tc = login_to_practice(self.user, self.practice)
        self.task = PracticeTodo.objects.create(
            practice=self.practice, title="Bump to today", priority="low"
        )

    def test_post_sets_due_date_to_today(self):
        response = self.tc.post(reverse("focus_queue_due_today", args=[self.task.pk]))
        self.assertEqual(response.status_code, 302)
        self.task.refresh_from_db()
        self.assertEqual(self.task.due_date, timezone.localdate())

    def test_bumps_task_to_top_of_queue(self):
        PracticeTodo.objects.create(practice=self.practice, title="Urgent", priority="urgent")
        self.tc.post(reverse("focus_queue_due_today", args=[self.task.pk]))
        response = self.tc.get(reverse("focus_queue"))
        titles = [t.title for t in response.context["tasks"]]
        self.assertEqual(titles, ["Bump to today", "Urgent"])

    def test_partial_returns_content_partial(self):
        response = self.tc.post(
            reverse("focus_queue_due_today", args=[self.task.pk]), HTTP_X_PARTIAL="1"
        )
        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, "includes/focus_queue_content.html")

    def test_get_not_allowed(self):
        response = self.tc.get(reverse("focus_queue_due_today", args=[self.task.pk]))
        self.assertEqual(response.status_code, 405)

    def test_cross_practice_404(self):
        other_practice = create_test_practice(slug="focus-queue-other-2")
        other_task = PracticeTodo.objects.create(practice=other_practice, title="Other")
        response = self.tc.post(reverse("focus_queue_due_today", args=[other_task.pk]))
        self.assertEqual(response.status_code, 404)


class FocusQueuePartialPaginationTest(TestCase):
    """The snooze / due-today swap shows the page it was clicked on, like the full page."""

    def setUp(self):
        self.practice = create_test_practice(slug="focus-queue-paging")
        self.user = User.objects.create_user(username="fqpaging", password="testpass123")
        link_user_to_practice(self.user, self.practice)
        self.tc = login_to_practice(self.user, self.practice)
        PracticeTodo.objects.bulk_create(
            PracticeTodo(practice=self.practice, title=f"Task {i}")
            for i in range(FOCUS_QUEUE_PAGE_SIZE + 10)
        )
        self.task = PracticeTodo.objects.filter(practice=self.practice).first()

    def _snooze(self, query: str = ""):
        return self.tc.post(
            reverse("focus_queue_snooze", args=[self.task.pk]) + query,
            {"days": "1"},
            HTTP_X_PARTIAL="1",
        )

    def test_partial_is_paginated(self):
        response = self._snooze()
        self.assertEqual(len(response.context["tasks"]), FOCUS_QUEUE_PAGE_SIZE)
        self.assertTrue(response.context["is_paginated"])
        self.assertContains(response, 'class="pagination"')

    def test_partial_keeps_the_page_it_was_clicked_on(self):
        response = self._snooze("?type=&page=2")
        self.assertEqual(response.context["page_obj"].number, 2)
        self.assertEqual(len(response.context["tasks"]), 9)

    def test_row_buttons_carry_the_page(self):
        response = self.tc.get(reverse("focus_queue") + "?page=2")
        self.assertContains(response, "?type=&amp;page=2")


class FocusQueueNewTaskReturnsToFilterTest(TestCase):
    """ "New task" on the Focus Queue returns to the queue as it was.

    TodoCreateView's success_url is already the queue, so the page was right —
    but the active ?type= filter was dropped, which for a queue you work through
    a filter at a time means coming back to a different view of it.
    """

    def setUp(self):
        self.practice = create_test_practice(slug="focus-queue-next")
        self.user = User.objects.create_user(username="fqnext", password="testpass123")
        link_user_to_practice(self.user, self.practice)
        self.tc = login_to_practice(self.user, self.practice)
        PracticeTodo.objects.create(
            practice=self.practice,
            title="Existing task",
            task_type="manual",
            due_date=timezone.localdate(),
        )

    def test_new_task_link_carries_the_active_filter(self):
        response = self.tc.get(reverse("focus_queue") + "?type=manual")
        self.assertContains(response, "next=/focus/%3Ftype%3Dmanual")

    def test_save_returns_to_the_filtered_queue(self):
        back = reverse("focus_queue") + "?type=manual"
        response = self.tc.post(
            f"{reverse('todo_create')}?next={back}",
            {
                "title": "Follow up with lab",
                "description": "",
                "category": "admin",
                "priority": "medium",
                "due_date": timezone.localdate().isoformat(),
                "next": back,
            },
        )
        self.assertRedirects(response, back, fetch_redirect_response=False)

    def test_unfiltered_queue_links_back_to_the_unfiltered_queue(self):
        response = self.tc.get(reverse("focus_queue"))
        self.assertContains(response, "next=/focus/")
