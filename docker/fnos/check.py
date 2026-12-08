import os
import socket
import sys
from urllib.request import urlopen

port = int(sys.argv[1])
with urlopen(f'http://127.0.0.1:{port}/app/gyresource/', timeout=10) as response:
    assert response.status == 200
    assert '光鸭资源'.encode() in response.read()
with socket.socket(socket.AF_UNIX) as client:
    client.settimeout(10)
    client.connect(os.environ['TRIM_APPDEST']+'/app.sock')
    client.sendall(b'GET /app/gyresource/ HTTP/1.0\r\nHost: localhost\r\n\r\n')
    body = b''
    while block := client.recv(65536):
        body += block
    assert body.startswith(b'HTTP/1.0 200'), body[:200]
    assert '光鸭资源'.encode() in body
print(f'TCP {port} and /app/gyresource/ Unix socket: OK')
