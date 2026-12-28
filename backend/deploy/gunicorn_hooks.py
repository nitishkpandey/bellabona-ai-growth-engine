"""What the server does besides answering requests."""


def post_worker_init(worker):
    """Delete expired requests every hour.

    Started here, in the process that answers visitors. Hosts may load the application before that
    process is split off, and a thread running at that moment can leave it with a lock that nobody
    releases.
    """
    from inbound.services import clean_up_every  # Needs the application, which is loaded by now.

    clean_up_every(3600)
