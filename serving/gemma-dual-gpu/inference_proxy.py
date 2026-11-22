"""Publish the inference API of a loopback llama.cpp router on selected IPv4 interfaces."""

import argparse
from http import HTTPStatus
from http.client import HTTPConnection, HTTPException
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import ipaddress
import json
import re
import threading
from urllib.parse import urlsplit

NETWORKS = {
    "lan": ipaddress.ip_network("192.168.0.0/16"),
    "tailscale": ipaddress.ip_network("100.64.0.0/10"),
}
PUBLIC_ROUTES = {
    "GET": {"/health", "/v1/health", "/models", "/v1/models", "/props"},
    "POST": {
        "/v1/chat/completions", "/v1/embeddings", "/v1/completions", "/v1/responses",
        "/completion", "/embeddings", "/tokenize", "/detokenize", "/apply-template",
        "/v1/chat/completions/input_tokens", "/v1/responses/input_tokens",
        "/v1/messages", "/v1/messages/count_tokens",
    },
}
RESPONSE_HEADERS = {
    "content-type", "content-length", "content-encoding", "cache-control", "retry-after",
}
MAX_BODY_BYTES = 16 * 1024 * 1024


class InferenceHandler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    timeout = 60

    def log_message(self, *_):
        pass

    def send_json_error(self, status, message):
        body = json.dumps({"error": {"code": int(status), "message": message,
                                    "type": "gateway_error"}}).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Connection", "close")
        self.end_headers()
        self.close_connection = True
        self.wfile.write(body)

    def forward(self):
        self.close_connection = True
        target = urlsplit(self.path)
        if (not self.path.startswith("/") or target.scheme or target.netloc or target.fragment
                or target.path not in PUBLIC_ROUTES[self.command]):
            self.send_json_error(HTTPStatus.NOT_FOUND, "API route not found.")
            return

        lengths = self.headers.get_all("Content-Length", [])
        if (self.headers.get("Transfer-Encoding") is not None or len(lengths) > 1
                or (lengths and not re.fullmatch(r"[0-9]{1,10}", lengths[0]))):
            self.send_json_error(HTTPStatus.BAD_REQUEST, "Send a single Content-Length header.")
            return
        length = int(lengths[0]) if lengths else 0
        if length > MAX_BODY_BYTES:
            self.send_json_error(HTTPStatus.REQUEST_ENTITY_TOO_LARGE, "Request exceeds 16 MiB.")
            return
        if self.command == "GET" and length:
            self.send_json_error(HTTPStatus.BAD_REQUEST, "GET requests cannot have a body.")
            return

        upstream = HTTPConnection("127.0.0.1", self.server.upstream_port, timeout=900)
        try:
            body = self.rfile.read(length) if self.command == "POST" else None
            if body is not None and len(body) != length:
                return
            headers = {"Connection": "close"}
            for name in ("Accept", "Content-Type"):
                if value := self.headers.get(name):
                    headers[name] = value
            # Reconstruct the request target so the checked path is the one sent upstream.
            path = target.path + ("?" + target.query if target.query else "")
            upstream.request(self.command, path, body=body, headers=headers)
            response = upstream.getresponse()
        except (OSError, HTTPException):
            upstream.close()
            try:
                self.send_json_error(HTTPStatus.BAD_GATEWAY, "The model router is unavailable.")
            except OSError:
                pass
            return

        try:
            with response:
                self.send_response(response.status)
                # http.client has already decoded Transfer-Encoding, including SSE chunk framing.
                for name, value in response.getheaders():
                    if name.lower() in RESPONSE_HEADERS:
                        self.send_header(name, value)
                self.send_header("Connection", "close")
                self.end_headers()
                while chunk := response.read1(65536):
                    self.wfile.write(chunk)
        except (OSError, HTTPException):
            # Closing both sockets also cancels a disconnected client's upstream stream.
            pass
        finally:
            upstream.close()

    do_GET = forward
    do_POST = forward


class InferenceServer(ThreadingHTTPServer):
    def __init__(self, address, peer_network, upstream_port):
        self.peer_network = peer_network
        self.upstream_port = upstream_port
        super().__init__(address, InferenceHandler)

    def verify_request(self, request, client_address):
        return ipaddress.ip_address(client_address[0]) in self.peer_network


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=18080)
    parser.add_argument("--upstream-port", type=int, default=18081)
    for name in NETWORKS:
        parser.add_argument("--" + name, action="append", default=[])
    args = parser.parse_args()
    interfaces = [(name, address)
                  for name in NETWORKS for address in getattr(args, name)]
    if not interfaces or len({address for _, address in interfaces}) != len(interfaces):
        parser.error("Provide at least one unique LAN or Tailscale IPv4 address.")

    servers = []
    try:
        for name, address in interfaces:
            network = NETWORKS[name]
            if ipaddress.ip_address(address) not in network:
                parser.error(f"Address outside {name} network: {address}")
            servers.append(InferenceServer((address, args.port), network, args.upstream_port))
        for server in servers:
            threading.Thread(target=server.serve_forever, daemon=True).start()
            print(f"Listening on {server.server_address[0]}:{server.server_port}", flush=True)
        threading.Event().wait()
    except KeyboardInterrupt:
        pass
    finally:
        for server in servers:
            server.server_close()


if __name__ == "__main__":
    main()
