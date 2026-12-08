"""fnOS 安装向导端口校验；旧系统也可保存并使用自定义端口。"""
import argparse
import os
from pathlib import Path
import socket
import sys
import tempfile


def configure_port(state: Path, value: str):
    if not value.isascii() or not value.isdecimal() or not 1024 <= int(value) <= 65535:
        raise ValueError('服务端口必须为 1024～65535 之间的整数。')
    port = int(value)
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        if hasattr(socket, 'SO_EXCLUSIVEADDRUSE'):
            probe.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        try:
            probe.bind(('0.0.0.0', port))
        except OSError as error:
            raise ValueError(f'端口 {port} 已被占用或不可用，请重新安装并选择其他端口。') from error
    state.mkdir(parents=True, exist_ok=True)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(mode='w', dir=state, delete=False, encoding='ascii') as output:
            temporary = Path(output.name)
            output.write(str(port) + '\n')
        temporary.replace(state/'service-port')
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
    return port


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--state', type=Path, required=True)
    parser.add_argument('--port', default='6575')
    args = parser.parse_args()
    try:
        configure_port(args.state, args.port)
    except (ValueError, OSError) as error:
        message = str(error)
        print(message, file=sys.stderr)
        if os.environ.get('TRIM_TEMP_LOGFILE'):
            Path(os.environ['TRIM_TEMP_LOGFILE']).write_text(message, encoding='utf-8')
        return 1
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
