#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""Tests for the pyzk-plus additions. Sockets are mocked; no device is touched."""
import os
import re
import unittest
from datetime import datetime, timedelta, timezone
from struct import pack, unpack
from unittest.mock import patch

import zk as zk_package
from zk import ZK, const
from zk.exception import ZKErrorConnection, ZKErrorResponse, ZKNetworkError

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
    socket.return_value.recv.reset_mock()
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



def recv_size(socket, n):
    """response_size passed to the n-th recv after connect."""
    return socket.return_value.recv.call_args_list[n][0][0]


@patch('zk.base.socket')
@patch('zk.base.ZK_helper')
class ReviewFixTest(unittest.TestCase):

    # 1: __encode_time keeps only year % 100
    def test_delete_before_rejects_year_outside_2000_2099(self, helper, socket):
        zk = connected(socket, helper, [])
        for bad in [datetime(1999, 12, 31), datetime(2100, 1, 1)]:
            self.assertRaises(ValueError, zk.delete_attendance_before, bad)
        self.assertEqual(sent(socket), [])

    def test_delete_range_rejects_year_outside_2000_2099(self, helper, socket):
        zk = connected(socket, helper, [])
        self.assertRaises(ValueError, zk.delete_attendance_range, datetime(1970, 1, 1), END)
        self.assertEqual(sent(socket), [])

    def test_delete_range_compares_wall_time(self, helper, socket):
        zk = connected(socket, helper, [])
        start = datetime(2026, 12, 1, 10, tzinfo=timezone(timedelta(hours=7)))
        end = datetime(2026, 12, 1, 5, tzinfo=timezone.utc)
        self.assertRaises(ValueError, zk.delete_attendance_range, start, end)
        self.assertEqual(sent(socket), [])

    # 2: user_id types and whitespace
    def test_bad_user_id_types(self, helper, socket):
        zk = connected(socket, helper, [])
        for bad in [None, b'10', True, 10.0]:
            self.assertRaises(TypeError, zk.set_attendance, bad, TS)
        for bad in [' 10', '10 ']:
            self.assertRaises(ValueError, zk.set_attendance, bad, TS)
        self.assertEqual(sent(socket), [])

    # 3: a timeout drops the connection so a late reply cannot shift later answers
    def test_write_timeout_drops_connection(self, helper, socket):
        zk = connected(socket, helper, [Exception('timed out')])
        self.assertRaises(ZKNetworkError, zk.set_attendance, '10', TS)
        self.assertFalse(zk.is_connect)
        socket.return_value.close.assert_called()
        self.assertRaises(ZKErrorConnection, zk.set_attendance, '11', TS)
        self.assertEqual([c for c, _ in sent(socket)], [3001])

    def test_refresh_timeout_returns_true_and_drops_connection(self, helper, socket):
        zk = connected(socket, helper, [ACK, Exception('timed out')])
        self.assertIs(zk.set_attendance('10', TS), True)
        self.assertFalse(zk.is_connect)

    def test_batch_timeout_sends_enable_then_drops(self, helper, socket):
        zk = connected(socket, helper, [ACK, ACK, Exception('timed out'), ACK, ACK])
        self.assertRaises(ZKNetworkError, zk.set_attendances, [R1, R2])
        self.assertEqual([c for c, _ in sent(socket)][-1], const.CMD_ENABLEDEVICE)
        self.assertFalse(zk.is_connect)

    def test_batch_refresh_timeout_drops_after_enable(self, helper, socket):
        zk = connected(socket, helper, [ACK, ACK, Exception('timed out'), ACK])
        self.assertEqual(zk.set_attendances([R1]), [])
        self.assertEqual([c for c, _ in sent(socket)], [D, S, F, E])
        self.assertFalse(zk.is_connect)

    def test_single_command_timeout_drops_connection(self, helper, socket):
        for call in [lambda zk: zk.delete_attendance_before(END), lambda zk: zk.sleep(),
                     lambda zk: zk.get_option('~OS')]:
            zk = connected(socket, helper, [Exception('timed out')])
            self.assertRaises(ZKNetworkError, call, zk)
            self.assertFalse(zk.is_connect)

    # 4: lost disable reply still sends enable
    def test_disable_timeout_still_sends_enable(self, helper, socket):
        zk = connected(socket, helper, [Exception('timed out'), ACK])
        with self.assertRaises(ZKNetworkError) as cm:
            zk.set_attendances([R1])
        self.assertEqual([c for c, _ in sent(socket)], [D, E])
        self.assertEqual(cm.exception.written, [])

    # 5: replies read with a 1024-byte buffer, like the PHP path verified on hardware
    def test_new_commands_read_1024(self, helper, socket):
        zk = connected(socket, helper, [ACK, ACK])
        zk.set_attendance('10', TS)
        self.assertEqual(recv_size(socket, 0), 1024)
        zk = connected(socket, helper, [ACK] * 4)
        zk.set_attendances([R1])
        self.assertEqual(recv_size(socket, 1), 1024)
        for call in [lambda zk: zk.delete_attendance_range(START, END),
                     lambda zk: zk.delete_attendance_before(END),
                     lambda zk: zk.set_option('A', 1), lambda zk: zk.sleep(),
                     lambda zk: zk.resume(), lambda zk: zk.clear_admin()]:
            zk = connected(socket, helper, [ACK, ACK])
            call(zk)
            self.assertEqual(recv_size(socket, 0), 1024)



class VersionTest(unittest.TestCase):

    def test_version_matches_setup(self):
        path = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'setup.py')
        setup_version = re.search(r"version='([^']+)'", open(path).read()).group(1)
        self.assertEqual('.'.join(map(str, zk_package.VERSION)), setup_version)


if __name__ == '__main__':
    unittest.main()
