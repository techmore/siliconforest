#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
# Copyright (c) 2026 SiliconForest contributors
"""guest/sf-net-check against host fixtures: no guest, and nothing leaves the loopback interface.

Needs perl. The TLS cases also need curl and openssl 3.4 or later; the image case needs what
test_wired_image needs. Both kinds report SKIPPED without them. A pass here is about the script's
classification, not about any guest's network.
"""
import http.server
import os
from pathlib import Path
import shutil
import ssl
import subprocess
import sys
import tempfile
import threading
import time
import unittest

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
SCRIPT = HERE / 'guest/sf-net-check'
CURL, OPENSSL, PERL = (shutil.which(n) for n in ('curl', 'openssl', 'perl'))
IMAGE_TOOLS = ('debugfs', 'mke2fs', 'sfdisk')
STAGES = ['interface', 'address', 'route', 'dns', 'clock', 'ca', 'https']
NOW = 1797000000            # a time after the script's floor, for the fixtures
# A guest whose network works. 10.0.2.15 is what QEMU's user network leases.
GOOD = """
sub interface_flags { 0x8863 }
sub interface_address { '10.0.2.15' }
sub route_source { '10.0.2.15' }
sub lookup { '192.0.2.80' }
sub now { %d }
""" % NOW
# Linux's own request numbers, to run the real probes against the host's loopback interface
LINUX = '($GETFLAGS, $GETADDR) = (0x8913, 0x8915);'


def http_date(seconds):
    return time.strftime('%a, %d %b %Y %H:%M:%S GMT', time.gmtime(seconds))


class Fixtures(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.work = Path(directory.name)
        self.ca = self.work / 'cert.pem'
        self.ca.write_text('-----BEGIN CERTIFICATE-----\nfixture\n-----END CERTIFICATE-----\n')
        self.resolv = self.work / 'resolv.conf'
        self.resolv.write_text('nameserver 10.0.2.3\n')
        self.curl_args = self.work / 'curl-args'
        self.fake_curl()

    def fake_curl(self, exit=0, code=200, verify=0, connect='0.1', tls='0.2', date=None, error='', body=None):
        """A curl that records its arguments and prints the script's -w line with these values."""
        date = http_date(NOW + 2) if date is None else date
        output = '\nSFNET-CURL|%s|%s|%s|%s|%s\n' % (code, verify, connect, tls, date)
        (self.work / 'curl-output').write_text(error + output)
        path = self.work / 'curl'
        path.write_text(body or '#!/bin/sh\nprintf "%%s\\n" "$@" > "%s"\ncat "%s"\nexit %d\n' % (
            self.curl_args, self.work / 'curl-output', exit))
        path.chmod(0o755)

    def run_perl(self, code, *args, env=None):
        return subprocess.run([PERL, '-e', code, str(SCRIPT), *args], capture_output=True, text=True, timeout=60,
                              env=dict(os.environ, **(env or {})))

    def check(self, overrides='', args=(), curl=None, ca=None, env=None):
        """Runs the script with its probes replaced; returns ({stage: (status, detail)}, last line, exit)."""
        code = """require shift; package SFNetCheck; no warnings 'redefine';
            $CURL = '%s'; $CA = '%s'; $RESOLV = '%s'; $RESOLVER = '%s/no-socket';
            eval q{%s %s; 1} or die $@; exit main(@ARGV);""" % (
            curl or self.work / 'curl', ca or self.ca, self.resolv, self.work, GOOD, overrides)
        r = self.run_perl(code, *args, env=env)
        self.assertEqual(r.stderr, '')
        lines = [l.split(' ', 3) for l in r.stdout.splitlines()]
        self.assertTrue(all(l[0] == 'SFNET' for l in lines), r.stdout)
        self.assertEqual([l[1] for l in lines], ['begin'] + STAGES + ['result'])
        self.output = r.stdout
        return {l[1]: (l[2], l[3]) for l in lines[1:-1]}, ' '.join(lines[-1][2:]), r.returncode

    def assert_statuses(self, stages, **expected):
        want = dict.fromkeys(STAGES, 'PASS')
        want.update(expected)
        self.assertEqual({k: v[0] for k, v in stages.items()}, want, self.output)

    def assert_first(self, overrides, first, detail, **statuses):
        stages, result, code = self.check(overrides)
        self.assert_statuses(stages, **statuses)
        self.assertEqual((result, code), ('FAIL first=' + first, 1))
        self.assertIn(detail, stages[first][1])
        return stages


@unittest.skipUnless(PERL, 'needs perl')
class NetCheck(Fixtures):
    def test_working_network(self):
        log = self.work / 'log'
        stages, result, code = self.check(args=['--log', str(log)])
        self.assert_statuses(stages)
        self.assertEqual((result, code), ('PASS', 0))
        self.assertIn('-2 s from the server', stages['clock'][1])
        self.assertEqual(log.read_text(), self.output)

    def test_interface(self):
        skipped = dict.fromkeys(['address', 'route', 'dns', 'https'], 'SKIP')
        for override, detail in (('sub interface_flags { $! = 6; undef }', 'en0: '),
                                 ('sub interface_flags { 0x8802 }', 'down'),
                                 ('sub interface_flags { 0x8823 }', 'not running')):
            with self.subTest(detail):
                self.assert_first(override, 'interface', detail, interface='FAIL', clock='UNPROVEN',
                                  ca='UNPROVEN', **skipped)
        self.assertFalse(self.curl_args.exists())

    def test_address(self):
        for address in ('undef', "'169.254.3.4'", "'0.0.0.0'"):
            with self.subTest(address):
                self.assert_first('sub interface_address { %s }' % address, 'address', 'no DHCP lease', address='FAIL',
                                  route='SKIP', dns='SKIP', https='SKIP', clock='UNPROVEN', ca='UNPROVEN')

    def test_route(self):
        for override, detail in (('sub route_source { $! = 101; undef }', 'no default route'),
                                 ("sub route_source { '10.9.9.9' }", 'uses 10.9.9.9')):
            with self.subTest(detail):
                self.assert_first(override, 'route', detail, route='FAIL', dns='SKIP', https='SKIP',
                                  clock='UNPROVEN', ca='UNPROVEN')

    def test_dns(self):
        statuses = dict(dns='FAIL', https='SKIP', clock='UNPROVEN', ca='UNPROVEN')
        self.assert_first("sub lookup { '' }", 'dns', 'resolver socket', **statuses)
        self.assert_first("$RESOLVER = '/dev/null'; sub lookup { '' }", 'dns', 'resolver socket', **statuses)
        started = time.monotonic()
        self.assert_first('$DNS_SECONDS = 1; sub lookup { sleep 30 }', 'dns', 'no answer in 1 s', **statuses)
        self.assertLess(time.monotonic() - started, 10)
        self.resolv.write_text('search lan\n')
        self.assert_first("sub lookup { '' }", 'dns', 'no nameserver', **statuses)
        self.assertFalse(self.curl_args.exists())

    def test_dns_with_a_resolver_names_the_server(self):
        import socket
        with socket.socket(socket.AF_UNIX) as s:
            s.bind(str(self.work / 'resolver'))
            self.assert_first("$RESOLVER = '%s'; sub lookup { '' }" % (self.work / 'resolver'), 'dns',
                              'nameserver 10.0.2.3', dns='FAIL', https='SKIP', clock='UNPROVEN', ca='UNPROVEN')

    def test_clock(self):
        self.fake_curl(exit=60, code='000', verify=9, tls='0', date='', error='certificate is not yet valid')
        self.assert_first('sub now { 60 }', 'clock', '1970-01-01', clock='FAIL', ca='UNPROVEN', https='FAIL')
        # plausible by itself, but the verified server disagrees
        self.fake_curl(date=http_date(NOW + 3600))
        self.assert_first('', 'clock', '-3600 s', clock='FAIL')
        for verify, what in ((9, 'not valid yet'), (10, 'expired')):
            self.fake_curl(exit=60, code='000', verify=verify, tls='0', date='')
            stages = self.assert_first('', 'https', what, clock='UNPROVEN', ca='UNPROVEN', https='FAIL')
            self.assertIn('suspect', stages['clock'][1])

    def test_an_unconfirmed_clock_is_not_a_pass(self):
        self.fake_curl(date='yesterday')
        self.assert_first('', 'clock', 'not compared', clock='UNPROVEN')

    def test_ca_bundle(self):
        self.ca.write_text('')
        self.assert_first('', 'ca', 'no certificate', ca='FAIL', https='SKIP', clock='UNPROVEN')
        self.ca.unlink()
        self.assert_first('', 'ca', 'No such file', ca='FAIL', https='SKIP', clock='UNPROVEN')
        self.assertFalse(self.curl_args.exists())

    def test_untrusted_chain(self):
        self.fake_curl(exit=60, code='000', verify=20, tls='0', date='')
        self.assert_first('', 'ca', 'verify result 20', ca='FAIL', https='FAIL', clock='UNPROVEN')

    def test_https(self):
        for values, detail in ((dict(exit=7, connect='0', tls='0'), 'no TCP connection'),
                               (dict(exit=28, connect='0', tls='0'), 'no TCP connection'),
                               (dict(exit=35, tls='0'), 'TCP connected, TLS failed'),
                               (dict(exit=6, connect='0', tls='0'), "curl's own lookup"),
                               (dict(exit=60, tls='0'), 'host name')):
            with self.subTest(detail, exit=values['exit']):
                self.fake_curl(code='000', date='', error='curl: words', **values)
                stages = self.assert_first('', 'https', detail, https='FAIL', clock='UNPROVEN', ca='UNPROVEN')
                self.assertIn('curl: words', stages['https'][1])
        self.fake_curl(exit=52, code='000', date='')
        self.assert_first('', 'https', 'no HTTP answer', https='FAIL', clock='UNPROVEN')

    def test_curl_missing_or_stuck(self):
        statuses = dict(https='FAIL', clock='UNPROVEN', ca='UNPROVEN')
        self.assert_first("$CURL = '/nonexistent/curl';", 'https', 'cannot run', **statuses)
        self.fake_curl(body='#!/bin/sh\nexec sleep 30\n')
        self.assert_first('$HTTPS_SECONDS = 1;', 'https', 'no result in 1 s', **statuses)

    def test_one_verified_request_without_ways_around_it(self):
        self.check(args=['--url', 'https://test.invalid:8443/a?b=c'])
        args = self.curl_args.read_text().splitlines()
        self.assertEqual(args[0], '-q')
        self.assertEqual(args[args.index('--cacert') + 1], str(self.ca))
        self.assertEqual(args[args.index('--proto') + 1], '=https')
        self.assertEqual([a for a in args if '://' in a], ['https://test.invalid:8443/a?b=c'])
        for option in ('-k', '--insecure', '-L', '--location', '--proxy-insecure', '--ssl-no-revoke'):
            self.assertNotIn(option, args)

    def test_usage(self):
        code = 'require shift; exit SFNetCheck::main(@ARGV)'
        for args in (['--url', 'http://example.com/'], ['--url', 'https://192.0.2.1/'], ['--url', 'https://u@h.test/'],
                     ['--url', 'https://h.test/{a,b}'], ['--interface', 'en0;x'], ['--insecure'], ['extra']):
            with self.subTest(args):
                r = self.run_perl(code, *args)
                self.assertEqual((r.returncode, r.stdout), (2, ''))
                self.assertIn('usage:', r.stderr)

    # ---- the real probes, on loopback

    @unittest.skipUnless(sys.platform == 'linux', 'uses Linux request numbers')
    def test_probes_read_the_kernel(self):
        code = """require shift; package SFNetCheck; %s
            printf "%%d %%s %%s", interface_flags('lo') & 0x49, interface_address('lo'),
                defined interface_flags('nosuch0') ? 'there' : 'absent';""" % LINUX
        r = self.run_perl(code)
        self.assertEqual((r.stdout, r.stderr), ('73 127.0.0.1 absent', ''))

    def test_darwin_request_numbers(self):
        # _IOWR('i', n, struct ifreq), 32 bytes: SIOCGIFFLAGS is 17, SIOCGIFADDR is 33
        r = self.run_perl('require shift; print "$SFNetCheck::GETFLAGS $SFNetCheck::GETADDR"')
        self.assertEqual(r.stdout.split(), [str(0xc0000000 | 32 << 16 | ord('i') << 8 | n) for n in (17, 33)])

    # ---- opt-in

    def test_nothing_in_the_release_installs_or_starts_it(self):
        for path in [*(ROOT / 'release').rglob('*'), *(HERE / 'guest').iterdir(), *HERE.glob('*.nix')]:
            if path.is_file() and path != SCRIPT:
                self.assertNotIn(b'sf-net-check', path.read_bytes(), path)

    @unittest.skipUnless(all(map(shutil.which, IMAGE_TOOLS)), 'needs ' + ', '.join(IMAGE_TOOLS))
    def test_documented_staging_adds_the_script_to_a_disk(self):
        from test_wired_image import make_disk, debugfs
        disk = make_disk(self.work)
        readme = (HERE / 'README.md').read_text()
        block = readme.split('<!-- sf-net-check staging -->\n```sh\n')[1].split('```')[0]
        subprocess.run(['sh', '-euc', block], cwd=ROOT, check=True, capture_output=True,
                       env=dict(os.environ, DISK=str(disk)))
        self.assertEqual(debugfs(disk, 'cat /usr/libexec/sf-net-check'), SCRIPT.read_text())
        self.assertRegex(debugfs(disk, 'stat /usr/libexec/sf-net-check'), r'Mode:\s+0755')


@unittest.skipUnless(PERL and CURL and OPENSSL, 'needs perl, curl and openssl')
class RealTLS(Fixtures):
    """The host's curl against a TLS server on 127.0.0.1, with a CA made for the test."""

    def setUp(self):
        super().setUp()
        self.make_ca('ca')
        self.make_ca('other')

    def openssl(self, *args):
        subprocess.run([OPENSSL, *map(str, args)], check=True, capture_output=True, cwd=self.work)

    def make_ca(self, name):
        self.openssl('req', '-x509', '-newkey', 'rsa:2048', '-nodes', '-subj', '/CN=test ' + name, '-keyout', name + '.key',
                     '-out', name + '.pem', '-not_before', '20200101000000Z', '-not_after', '20900101000000Z')

    def serve(self, name='localhost', start='20200101000000Z', end='20900101000000Z', version=None):
        self.openssl('req', '-x509', '-newkey', 'rsa:2048', '-nodes', '-subj', '/CN=server', '-CA', 'ca.pem', '-CAkey',
                     'ca.key', '-addext', 'subjectAltName=DNS:' + name, '-addext', 'basicConstraints=critical,CA:FALSE',
                     '-keyout', 'server.key', '-out', 'server.pem', '-not_before', start, '-not_after', end)
        requests = []

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_HEAD(self):
                requests.append(self.path)
                self.send_response(302)
                self.send_header('Location', 'https://localhost:1/elsewhere')
                self.end_headers()

            def log_message(self, *args):
                pass

        class Server(http.server.ThreadingHTTPServer):
            def handle_error(self, *args):      # refused handshakes are the point of some cases
                pass
        server = Server(('127.0.0.1', 0), Handler)
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(self.work / 'server.pem', self.work / 'server.key')
        server.socket = context.wrap_socket(server.socket, server_side=True)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.requests = requests
        return 'https://localhost:%d/' % server.server_address[1]

    def fetch(self, url, ca='ca', env=None):
        return self.check('sub now { time } $FLOOR = 0;', args=['--url', url], curl=CURL,
                          ca=self.work / (ca + '.pem'), env=env)

    def test_verified_and_redirect_not_followed(self):
        stages, result, code = self.fetch(self.serve())
        self.assert_statuses(stages)
        self.assertEqual((result, code), ('PASS', 0))
        self.assertIn('HTTP 302', stages['https'][1])
        self.assertEqual(self.requests, ['/'])

    def test_issuer_not_in_the_bundle(self):
        stages, result, _ = self.fetch(self.serve(), ca='other')
        self.assert_statuses(stages, ca='FAIL', https='FAIL', clock='UNPROVEN')
        self.assertEqual(result, 'FAIL first=ca')
        self.assertEqual(self.requests, [])

    def test_environment_cannot_relax_verification(self):
        (self.work / '.curlrc').write_text('insecure\n')
        env = dict(HOME=str(self.work), CURL_HOME=str(self.work), SSL_CERT_FILE=str(self.work / 'ca.pem'),
                   CURL_CA_BUNDLE=str(self.work / 'ca.pem'), https_proxy='http://127.0.0.1:1')
        url = self.serve()
        self.assertEqual(self.fetch(url, ca='other', env=env)[1], 'FAIL first=ca')
        self.assertEqual(self.requests, [])
        self.assertEqual(self.fetch(url, env=env)[1], 'PASS')

    def test_certificate_dates(self):
        for dates, what in ((dict(end='20210101000000Z'), 'expired'), (dict(start='20800101000000Z'), 'not valid yet')):
            with self.subTest(what):
                stages, result, _ = self.fetch(self.serve(**dates))
                self.assert_statuses(stages, clock='UNPROVEN', ca='UNPROVEN', https='FAIL')
                self.assertIn(what, stages['https'][1])
                self.assertIn('suspect', stages['clock'][1])

    def test_wrong_host_name(self):
        stages, result, _ = self.fetch(self.serve(name='other.test'))
        self.assert_statuses(stages, clock='UNPROVEN', ca='UNPROVEN', https='FAIL')
        self.assertIn('host name', stages['https'][1])

    def test_nobody_listens(self):
        import socket
        with socket.socket() as s:
            s.bind(('127.0.0.1', 0))
            stages, result, _ = self.fetch('https://localhost:%d/' % s.getsockname()[1])
        self.assert_statuses(stages, clock='UNPROVEN', ca='UNPROVEN', https='FAIL')
        self.assertIn('no TCP connection', stages['https'][1])


if __name__ == '__main__':
    unittest.main()
