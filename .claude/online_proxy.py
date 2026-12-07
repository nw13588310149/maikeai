"""把本机 5280 端口的请求原样转发到线上 https://maikeai.cn，供内置浏览器查看线上站点。"""
import http.client
import ssl
import sys
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

UPSTREAM = 'maikeai.cn'
PORT = int(sys.argv[1]) if len(sys.argv) > 1 else 5280
HOP = {'connection', 'keep-alive', 'proxy-authenticate', 'proxy-authorization', 'te', 'trailers',
       'transfer-encoding', 'upgrade', 'host', 'content-length', 'accept-encoding'}
CTX = ssl.create_default_context()


class Proxy(BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.1'

    def _forward(self) -> None:
        length = int(self.headers.get('Content-Length') or 0)
        body = self.rfile.read(length) if length else None
        headers = {k: v for k, v in self.headers.items() if k.lower() not in HOP}
        headers['Host'] = UPSTREAM
        for k in ('Origin', 'Referer'):
            if k in headers:
                headers[k] = headers[k].replace(f'http://localhost:{PORT}', f'https://{UPSTREAM}') \
                    .replace(f'http://127.0.0.1:{PORT}', f'https://{UPSTREAM}')
        conn = http.client.HTTPSConnection(UPSTREAM, 443, timeout=120, context=CTX)
        try:
            conn.request(self.command, self.path, body=body, headers=headers)
            resp = conn.getresponse()
            stream = 'text/event-stream' in (resp.getheader('Content-Type') or '')
            no_body = self.command == 'HEAD' or resp.status in (204, 304) or resp.status < 200
            data = b'' if (stream or no_body) else resp.read()
            self.send_response(resp.status, resp.reason)
            for k, v in resp.getheaders():
                kl = k.lower()
                if kl in HOP:
                    continue
                if kl == 'location':
                    v = v.replace(f'https://{UPSTREAM}', '').replace(f'http://{UPSTREAM}', '') or '/'
                if kl == 'set-cookie':
                    v = v.replace('; Secure', '').replace(f'Domain={UPSTREAM}', '').replace(f'Domain=.{UPSTREAM}', '')
                self.send_header(k, v)
            self.send_header('Connection', 'close')
            if not stream:
                if not no_body:
                    self.send_header('Content-Length', str(len(data)))
                self.end_headers()
                if data:
                    self.wfile.write(data)
                self.wfile.flush()
                return
            self.send_header('Transfer-Encoding', 'chunked')
            self.end_headers()
            # 逐块转发，保证对话的流式返回不被攒住
            while True:
                chunk = resp.read1(65536)
                if not chunk:
                    break
                self.wfile.write(b'%x\r\n%s\r\n' % (len(chunk), chunk))
                self.wfile.flush()
            self.wfile.write(b'0\r\n\r\n')
            self.wfile.flush()
        except Exception as exc:
            try:
                self.send_error(502, f'upstream error: {exc}')
            except Exception:
                pass
        finally:
            conn.close()
            self.close_connection = True

    do_GET = do_POST = do_PUT = do_DELETE = do_PATCH = do_HEAD = do_OPTIONS = _forward

    def log_message(self, fmt: str, *args) -> None:
        sys.stderr.write('%s %s\n' % (self.command, self.path))


if __name__ == '__main__':
    ThreadingHTTPServer(('127.0.0.1', PORT), Proxy).serve_forever()
