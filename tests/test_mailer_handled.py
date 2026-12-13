#!/usr/bin/env python3
# -*- coding: utf-8 -*-
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Deepak Danodia (https://github.com/Zevorylian)
"""Regression tests for AVB-MAIL-UNSEEN-REPLAY.

The bot reads the inbox with BODY.PEEK, so reading marks nothing as read, and it remembers
the Message-IDs it has answered in MAIL_STATE_FILE - a file on the app's own disk. On Render
that disk is ephemeral, so every redeploy forgot each id it had answered while the mail was
still UNSEEN in the mailbox, and the same mail was read, answered and acknowledged again: a
duplicate auto-reply to a real person, and a second acknowledgement to a security report.

The fix is a second, restart-proof record: the messages a cycle dealt with are flagged \\Seen
in the mailbox itself. These tests drive a stateful fake mailbox, so the restart case is
exercised end to end instead of asserted against source text.

Run: python3 -m unittest discover -s tests -t .
"""

import asyncio
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import mailer  # noqa: E402


class _Mailbox:
    """A mailbox that remembers its own \\Seen flags, the way a real IMAP server does."""

    def __init__(self, raws):
        self.raws = list(raws)
        self.seen = [False] * len(self.raws)
        self.stored = []
        self.selected = []
        self.closed = 0
        self.logged_out = 0
        self.store_error = None

    def login(self, user, pw):
        return ("OK", [b"logged in"])

    def select(self, mailbox, readonly=False):
        self.selected.append((mailbox, readonly))
        return ("OK", [b"1"])

    def search(self, charset, *criteria):
        if criteria and criteria[-1] == "UNSEEN":
            nums = [str(i + 1).encode() for i, was_seen in enumerate(self.seen) if not was_seen]
            return ("OK", [b" ".join(nums)])
        return ("OK", [b" ".join(str(i + 1).encode() for i in range(len(self.raws)))])

    def fetch(self, num, spec):
        idx = int(num) - 1
        return ("OK", [(b"1 (BODY[] {%d}" % len(self.raws[idx]), self.raws[idx]), b")"])

    def store(self, num, flag, value):
        if self.store_error:
            raise self.store_error
        self.stored.append((str(num), flag, value))
        if "Seen" in value:
            self.seen[int(num) - 1] = True
        return ("OK", [b"1"])

    def close(self):
        self.closed += 1
        return ("OK", [])

    def logout(self):
        self.logged_out += 1
        return ("BYE", [])


class HandledMailTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self._old = (mailer.ENABLED, mailer.RECEIVE, mailer.IMAP_HOST, mailer.IMAP_USER,
                     mailer.IMAP_PASS, mailer.STATE_FILE, mailer._STATE, mailer._LAST_ERROR,
                     mailer.MARK_HANDLED, mailer._imap_connect)
        mailer.ENABLED = True
        mailer.RECEIVE = True
        mailer.IMAP_HOST = "imap.example.com"
        mailer.IMAP_USER = "bot@avenor.is-cool.dev"
        mailer.IMAP_PASS = "secret"
        mailer.STATE_FILE = os.path.join(self.tmp, "state.json")
        mailer._STATE = None
        mailer._LAST_ERROR = ""
        mailer.MARK_HANDLED = True

    def tearDown(self):
        (mailer.ENABLED, mailer.RECEIVE, mailer.IMAP_HOST, mailer.IMAP_USER, mailer.IMAP_PASS,
         mailer.STATE_FILE, mailer._STATE, mailer._LAST_ERROR, mailer.MARK_HANDLED,
         mailer._imap_connect) = self._old

    def _use(self, box):
        mailer._imap_connect = lambda: box

    def _raw(self, subject, sender="asha@example.com"):
        return mailer.build_message(sender, subject, "body").as_bytes()

    # ---- what a fetch hands back --------------------------------------------------------
    def test_a_fetch_returns_the_number_the_caller_needs_to_flag_it(self):
        box = _Mailbox([self._raw("one"), self._raw("two")])
        self._use(box)
        got = mailer._fetch_unseen_sync(5)
        self.assertEqual([seq for seq, _ in got], ["1", "2"])
        self.assertIn(b"Subject: one", got[0][1])
        self.assertEqual(box.stored, [])        # reading still marks nothing read

    # ---- the flag ----------------------------------------------------------------------
    def test_handled_mail_is_flagged_seen_and_reading_it_did_not_do_it(self):
        box = _Mailbox([self._raw("one"), self._raw("two")])
        self._use(box)
        mailer._fetch_unseen_sync(5)
        self.assertEqual(box.seen, [False, False])
        self.assertEqual(asyncio.run(mailer.mark_handled(["1"])), 1)
        self.assertEqual(box.seen, [True, False])
        self.assertEqual(box.stored, [("1", "+FLAGS", "(\\Seen)")])

    def test_a_single_number_is_accepted(self):
        box = _Mailbox([self._raw("one")])
        self._use(box)
        self.assertEqual(asyncio.run(mailer.mark_handled(1)), 1)
        self.assertEqual(box.seen, [True])

    # ---- the defect this file exists for -----------------------------------------------
    def test_a_restart_cannot_answer_the_same_mail_twice(self):
        box = _Mailbox([self._raw("hello there")])
        self._use(box)
        # cycle 1: read it, answer it, flag it
        got = mailer._fetch_unseen_sync(5)
        self.assertEqual(len(got), 1)
        mailer.mark_seen("<abc@example.com>")
        self.assertEqual(asyncio.run(mailer.mark_handled([got[0][0]])), 1)
        # redeploy on an ephemeral disk: the state file is gone with the container
        mailer._STATE = None
        if os.path.exists(mailer.STATE_FILE):
            os.remove(mailer.STATE_FILE)
        self.assertFalse(mailer.already_seen("<abc@example.com>"))
        # cycle 2: the mailbox itself remembers, so there is nothing left to answer
        self.assertEqual(mailer._fetch_unseen_sync(5), [])

    # ---- failure paths -----------------------------------------------------------------
    def test_the_switch_turns_flagging_off(self):
        box = _Mailbox([self._raw("one")])
        self._use(box)
        mailer.MARK_HANDLED = False
        self.assertEqual(asyncio.run(mailer.mark_handled(["1"])), 0)
        self.assertEqual(box.stored, [])
        self.assertEqual(box.seen, [False])

    def test_a_mailbox_that_refuses_store_is_reported_not_raised(self):
        box = _Mailbox([self._raw("one")])
        box.store_error = OSError("store not permitted")
        self._use(box)
        self.assertEqual(asyncio.run(mailer.mark_handled(["1"])), 0)
        self.assertEqual(box.stored, [])
        self.assertEqual(box.closed, 1)         # the connection is still cleaned up

    def test_an_unreachable_mailbox_never_raises(self):
        def boom():
            raise OSError("no route to host")
        mailer._imap_connect = boom
        self.assertEqual(asyncio.run(mailer.mark_handled(["1", "2"])), 0)
        self.assertIn("no route to host", mailer._LAST_ERROR)

    def test_nothing_to_flag_opens_no_connection(self):
        def boom():
            raise AssertionError("mark_handled connected with nothing to do")
        mailer._imap_connect = boom
        self.assertEqual(asyncio.run(mailer.mark_handled([])), 0)
        self.assertEqual(asyncio.run(mailer.mark_handled("")), 0)


if __name__ == "__main__":
    unittest.main()
