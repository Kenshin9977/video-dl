"""The queue's state: what gets added, what moves, what can be removed or retried."""

from gui.download_queue import DONE, DOWNLOADING, ERROR, WAITING, DownloadQueue


def _queue(*urls):
    queue = DownloadQueue()
    for url in urls:
        queue.add(url)
    return queue


class TestAdding:
    def test_several_links_at_once_one_per_line(self):
        queue = DownloadQueue()

        added, skipped = queue.add_text("https://a.example/1\n\n  https://b.example/2  \nnot a link\n")

        assert (added, skipped) == (2, 1)
        assert queue.waiting_urls() == ["https://a.example/1", "https://b.example/2"]

    def test_a_link_already_waiting_is_not_queued_twice(self):
        queue = _queue("https://a.example/1")

        assert queue.add_text("https://a.example/1") == (0, 0)
        assert len(queue.items) == 1

    def test_a_link_done_before_can_be_queued_again(self):
        queue = _queue("https://a.example/1")
        queue.finish(queue.items[0])

        assert queue.add_text("https://a.example/1") == (1, 0)

    def test_in_front(self):
        queue = _queue("https://a.example/1")

        queue.add("https://b.example/2", front=True)

        assert queue.waiting_urls() == ["https://b.example/2", "https://a.example/1"]


class TestMovingAlong:
    def test_the_next_waiting_skips_the_rest(self):
        queue = _queue("https://a.example/1", "https://a.example/2", "https://a.example/3")
        first, second, _ = queue.items
        queue.start(first)
        queue.fail(first, "HTTP Error 404")

        assert queue.next_waiting() is second

    def test_a_cancel_puts_the_item_back(self):
        queue = _queue("https://a.example/1")
        item = queue.items[0]
        queue.start(item)
        item.progress = 0.4

        queue.put_back(item)

        assert (item.status, item.progress) == (WAITING, 0.0)

    def test_done_keeps_the_title(self):
        queue = _queue("https://a.example/1")
        queue.finish(queue.items[0], "A video")

        assert (queue.items[0].status, queue.items[0].message) == (DONE, "A video")


class TestRemoveAndRetry:
    def test_the_download_in_progress_cannot_be_removed(self):
        queue = _queue("https://a.example/1", "https://a.example/2")
        running, waiting = queue.items
        queue.start(running)

        assert not queue.remove(running.id)
        assert queue.remove(waiting.id)
        assert queue.items == [running]
        assert running.status == DOWNLOADING

    def test_only_a_failure_can_be_retried(self):
        queue = _queue("https://a.example/1", "https://a.example/2")
        failed, waiting = queue.items
        queue.fail(failed, "boom")

        assert queue.retry(failed.id)
        assert (failed.status, failed.message) == (WAITING, "")
        assert not queue.retry(waiting.id)

    def test_clear_keeps_the_download_in_progress(self):
        queue = _queue("https://a.example/1", "https://a.example/2")
        queue.start(queue.items[0])

        queue.clear()

        assert [item.url for item in queue.items] == ["https://a.example/1"]

    def test_the_badge_counts_what_is_not_done_failures_included(self):
        queue = _queue("https://a.example/1", "https://a.example/2", "https://a.example/3")
        queue.finish(queue.items[0])
        queue.fail(queue.items[1], "boom")

        assert queue.unfinished_count() == 2
        queue.clear_finished()
        assert [item.status for item in queue.items] == [ERROR, WAITING]
