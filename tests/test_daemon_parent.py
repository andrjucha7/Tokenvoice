from tokenvoice.daemon import watch_parent


def test_exits_when_parent_changes():
    pids = iter([500, 500, 1])
    exits = []
    watch_parent(500, getppid=lambda: next(pids), exit=lambda: exits.append(True), sleep=lambda s: None)
    assert exits == [True]


def test_keeps_running_while_parent_lives():
    calls = []

    def getppid():
        calls.append(1)
        if len(calls) > 3:
            raise StopIteration  # end the loop for the test
        return 500

    exits = []
    try:
        watch_parent(500, getppid=getppid, exit=lambda: exits.append(True), sleep=lambda s: None)
    except StopIteration:
        pass
    assert exits == []
