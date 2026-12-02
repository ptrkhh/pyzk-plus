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


R1 = {'user_id': '10', 'timestamp': TS}
R2 = {'user_id': '11', 'timestamp': TS, 'punch': 1}
D, E, S, F = const.CMD_DISABLEDEVICE, const.CMD_ENABLEDEVICE, 3001, const.CMD_REFRESHDATA


@patch('zk.base.socket')
@patch('zk.base.ZK_helper')
class SetAttendancesTest(unittest.TestCase):

    def test_all_written(self, helper, socket):
        zk = connected(socket, helper, [ACK] * 5)
        self.assertEqual(zk.set_attendances([R1, R2]), [])
        self.assertEqual([c for c, _ in sent(socket)], [D, S, S, F, E])

    def test_one_refused(self, helper, socket):
        zk = connected(socket, helper, [ACK, NAK, ACK, ACK, ACK])
        self.assertEqual(zk.set_attendances([R1, R2]), [R1])
        self.assertEqual([c for c, _ in sent(socket)], [D, S, S, F, E])

    def test_all_refused_no_refresh(self, helper, socket):
        zk = connected(socket, helper, [ACK, NAK, NAK, ACK])
        self.assertEqual(zk.set_attendances([R1, R2]), [R1, R2])
        self.assertEqual([c for c, _ in sent(socket)], [D, S, S, E])

    def test_invalid_record_before_disable(self, helper, socket):
        zk = connected(socket, helper, [])
        for bad in [{'user_id': '', 'timestamp': TS}, {'user_id': '10'},
                    {'user_id': '10', 'timestamp': '2026-12-01'}]:
            self.assertRaises((ValueError, TypeError), zk.set_attendances, [R1, bad])
        self.assertEqual(sent(socket), [])

    def test_network_error_mid_batch_carries_written(self, helper, socket):
        zk = connected(socket, helper, [ACK, ACK, Exception('timed out'), ACK, ACK])
        with self.assertRaises(ZKNetworkError) as cm:
            zk.set_attendances([R1, R2])
        self.assertEqual(cm.exception.written, [R1])
        self.assertEqual([c for c, _ in sent(socket)], [D, S, S, F, E])

    def test_enable_failure_carries_written(self, helper, socket):
        zk = connected(socket, helper, [ACK, ACK, ACK, NAK])
        with self.assertRaises(ZKErrorResponse) as cm:
            zk.set_attendances([R1])
        self.assertEqual(cm.exception.written, [R1])

    def test_generator_records(self, helper, socket):
        zk = connected(socket, helper, [ACK] * 5)
        self.assertEqual(zk.set_attendances(r for r in [R1, R2]), [])
        self.assertEqual([c for c, _ in sent(socket)].count(S), 2)

    def test_empty_records_touch_nothing(self, helper, socket):
        zk = connected(socket, helper, [])
        self.assertEqual(zk.set_attendances([]), [])
        self.assertEqual(sent(socket), [])


START, END = datetime(2026, 12, 1), datetime(2026, 12, 1, 23, 59, 59)


@patch('zk.base.socket')
@patch('zk.base.ZK_helper')
class DeleteAttendanceTest(unittest.TestCase):

    def test_range_payload_and_refresh(self, helper, socket):
        zk = connected(socket, helper, [ACK, ACK])
        self.assertIs(zk.delete_attendance_range(START, END), True)
        self.assertEqual(sent(socket), [(10005, pack('<II', 865123200, 865209599)),
                                        (const.CMD_REFRESHDATA, b'')])

    def test_before_payload(self, helper, socket):
        zk = connected(socket, helper, [ACK, ACK])
        zk.delete_attendance_before(END)
        self.assertEqual(sent(socket)[0], (10006, pack('<I', 865209599)))

    def test_refused_raises_no_refresh(self, helper, socket):
        zk = connected(socket, helper, [NAK, NAK])
        self.assertRaises(ZKErrorResponse, zk.delete_attendance_range, START, END)
        self.assertRaises(ZKErrorResponse, zk.delete_attendance_before, END)
        self.assertEqual([c for c, _ in sent(socket)], [10005, 10006])

    def test_reversed_range(self, helper, socket):
        zk = connected(socket, helper, [])
        self.assertRaises(ValueError, zk.delete_attendance_range, END, START)
        self.assertEqual(sent(socket), [])


@patch('zk.base.socket')
@patch('zk.base.ZK_helper')
class DeviceCommandTest(unittest.TestCase):

    def test_get_option(self, helper, socket):
        zk = connected(socket, helper, [ACK + b'~OS= Linux \x00junk'])
        self.assertEqual(zk.get_option('~OS'), 'Linux')
        self.assertEqual(sent(socket), [(const.CMD_OPTIONS_RRQ, b'~OS\x00')])

    def test_get_option_without_equals(self, helper, socket):
        zk = connected(socket, helper, [ACK + b'Linux\x00'])
        self.assertEqual(zk.get_option('~OS'), 'Linux')

    def test_get_os_version(self, helper, socket):
        zk = connected(socket, helper, [ACK + b'~OS=1\x00'])
        self.assertEqual(zk.get_os_version(), '1')
        self.assertEqual(sent(socket)[0][1], b'~OS\x00')

    def test_set_option(self, helper, socket):
        zk = connected(socket, helper, [ACK])
        self.assertIs(zk.set_option('Volume', 5), True)
        self.assertEqual(sent(socket), [(const.CMD_OPTIONS_WRQ, b'Volume=5\x00')])

    def test_simple_commands(self, helper, socket):
        zk = connected(socket, helper, [ACK] * 3)
        self.assertIs(zk.sleep(), True)
        self.assertIs(zk.resume(), True)
        self.assertIs(zk.clear_admin(), True)
        self.assertEqual(sent(socket), [(const.CMD_SLEEP, b'\x00\x00'),
                                        (const.CMD_RESUME, b'\x00\x00'),
                                        (const.CMD_CLEAR_ADMIN, b'')])

    def test_refusals_raise(self, helper, socket):
        zk = connected(socket, helper, [NAK] * 5)
        for call in [lambda: zk.get_option('~OS'), lambda: zk.set_option('A', 1),
                     zk.sleep, zk.resume, zk.clear_admin]:
            self.assertRaises(ZKErrorResponse, call)


@patch('zk.base.time')
@patch('zk.base.socket')
@patch('zk.base.ZK_helper')
class ConnectRetryTest(unittest.TestCase):

    def _zk(self, helper, socket, replies):
        helper.return_value.test_ping.return_value = True
        socket.return_value.recv.side_effect = replies
        return ZK('192.168.1.201', force_udp=True)

    def test_default_single_attempt(self, helper, socket, time):
        zk = self._zk(helper, socket, [Exception('t'), ACK])
        self.assertRaises(ZKNetworkError, zk.connect)
        self.assertEqual(socket.return_value.sendto.call_count, 1)
        time.sleep.assert_not_called()

    def test_retries_then_connects(self, helper, socket, time):
        zk = self._zk(helper, socket, [Exception('t'), Exception('t'), ACK])
        self.assertIs(zk.connect(attempts=3), zk)
        self.assertEqual([c[0][0] for c in time.sleep.call_args_list], [0.5, 1.0])
        self.assertGreaterEqual(socket.return_value.close.call_count, 2)

    def test_gives_up_after_attempts(self, helper, socket, time):
        zk = self._zk(helper, socket, [Exception('t')] * 3)
        self.assertRaises(ZKNetworkError, zk.connect, attempts=3, retry_delay=2)
        self.assertEqual([c[0][0] for c in time.sleep.call_args_list], [2, 4])

    def test_auth_error_not_retried(self, helper, socket, time):
        unauth = pack('<4H', const.CMD_ACK_UNAUTH, 0, 0xfb2f, 0)
        zk = self._zk(helper, socket, [unauth, unauth])
        self.assertRaises(ZKErrorResponse, zk.connect, attempts=3)
        time.sleep.assert_not_called()

    def test_attempts_below_one(self, helper, socket, time):
        zk = self._zk(helper, socket, [])
        self.assertRaises(ValueError, zk.connect, attempts=0)


if __name__ == '__main__':
    unittest.main()
