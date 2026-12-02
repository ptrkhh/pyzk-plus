#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Tests for the pyzk-plus additions. Sockets are mocked; no device is touched."""
import unittest
from datetime import datetime
from struct import pack, unpack
from unittest.mock import patch

from zk import ZK, const
from zk.exception import ZKErrorResponse, ZKNetworkError

ACK = pack('<4H', const.CMD_ACK_OK, 0, 0xfb2f, 0)
NAK = pack('<4H', const.CMD_ACK_ERROR, 0, 0xfb2f, 0)
TS = datetime(2026, 12, 1, 8, 54, 26)


def connected(socket, helper, replies):
    """Connected UDP ZK; replies = recv results after connect (bytes or Exception instances)."""
    helper.return_value.test_ping.return_value = True
    socket.return_value.recv.side_effect = [ACK] + list(replies)
    zk = ZK('192.168.1.201', force_udp=True)
    zk.connect()
    socket.return_value.sendto.reset_mock()
    return zk


def sent(socket):
    """[(command, payload)] sent since connect."""
    return [(unpack('<H', c[0][0][:2])[0], c[0][0][8:])
            for c in socket.return_value.sendto.call_args_list]


PAYLOAD = (b'TableName=ATT_LOG\r\nUser_PIN=10\tVerify_Type=1\t'
           b'Verify_Time=2026-12-01T08:54:26\tStatus=0\tWork_Code_ID=0\x00')


@patch('zk.base.socket')
@patch('zk.base.ZK_helper')
class SetAttendanceTest(unittest.TestCase):

    def test_payload_and_refresh(self, helper, socket):
        zk = connected(socket, helper, [ACK, ACK])
        self.assertIs(zk.set_attendance('10', TS), True)
        self.assertEqual(sent(socket), [(3001, PAYLOAD), (const.CMD_REFRESHDATA, b'')])

    def test_int_user_id(self, helper, socket):
        zk = connected(socket, helper, [ACK, ACK])
        zk.set_attendance(10, TS)
        self.assertEqual(sent(socket)[0][1], PAYLOAD)

    def test_checkout_status_workcode(self, helper, socket):
        zk = connected(socket, helper, [ACK, ACK])
        zk.set_attendance('10', TS, punch=1, status=15, work_code=7)
        self.assertIn(b'Verify_Type=15\t', sent(socket)[0][1])
        self.assertIn(b'Status=1\tWork_Code_ID=7\x00', sent(socket)[0][1])

    def test_refused_raises_no_refresh(self, helper, socket):
        zk = connected(socket, helper, [NAK])
        self.assertRaises(ZKErrorResponse, zk.set_attendance, '10', TS)
        self.assertEqual([c for c, _ in sent(socket)], [3001])

    def test_refresh_failure_still_true(self, helper, socket):
        zk = connected(socket, helper, [ACK, NAK])
        self.assertIs(zk.set_attendance('10', TS), True)

    def test_timeout_after_send_raises_once(self, helper, socket):
        zk = connected(socket, helper, [Exception('timed out')])
        self.assertRaises(ZKNetworkError, zk.set_attendance, '10', TS)
        self.assertEqual([c for c, _ in sent(socket)], [3001])

    def test_bad_user_id(self, helper, socket):
        zk = connected(socket, helper, [])
        for bad in ['', '1\t2', '1\r', '1\n', '1\x00']:
            self.assertRaises(ValueError, zk.set_attendance, bad, TS)
        self.assertEqual(sent(socket), [])

    def test_timestamp_must_be_datetime(self, helper, socket):
        zk = connected(socket, helper, [])
        self.assertRaises(TypeError, zk.set_attendance, '10', '2026-12-01 08:54:26')
        self.assertEqual(sent(socket), [])


if __name__ == '__main__':
    unittest.main()
