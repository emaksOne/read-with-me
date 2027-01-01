"""Text mode: a book's pages as text that wraps to a phone's screen.

`service` queues pages and keeps the results; `worker` runs the conversion in its own
process. The conversion itself goes `pdf_page` (what is on the page) -> `lines` ->
`drawings` -> `blocks`, steered by `book_profile` and put together in `converter`.
"""
