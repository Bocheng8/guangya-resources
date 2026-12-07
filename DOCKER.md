# Docker 部署

无需飞牛系统。安装 Docker Engine 与 Docker Compose 后即可部署。

## 拉取镜像启动

下载仓库根目录的 `docker-compose.yml`，在所在目录运行：

```sh
docker compose pull
docker compose up -d
```

打开 `http://设备IP:6575/`。无需登录应用账号。默认支持 Linux amd64、arm64。

## 从源码构建

访问镜像仓库不便时，可直接从本仓库构建：

```sh
git clone https://github.com/Bocheng8/guangya-resources.git
cd guangya-resources
docker compose up -d --build
```

需要更换访问端口时，将 `.env.example` 复制为 `.env`，修改其中的 `GUANGYA_PORT=6575`（例如改为 `GUANGYA_PORT=8080`），然后执行 `docker compose up -d`。也可以直接修改 Compose 的端口映射左侧；容器内服务保持 6575。

## 数据与更新

应用以普通用户运行。`guangya-data` 保存资源目录及数据源配置，`guangya-cache` 保存同步缓存。首次运行复制镜像内的目录，后续重启、升级不会覆盖已有配置。

默认从 GitHub 主目录更新，失败时请求微云备用目录，均不可用时保留已保存的目录。帖子图片由浏览器根据 HTTPS 地址直接加载。

更新应用镜像：

```sh
docker compose pull
docker compose up -d
```

从源码部署则执行 `git pull` 后运行 `docker compose up -d --build`。

停止使用：`docker compose down`。该命令保留数据卷；不要添加 `-v`，除非确实需要删除自己的全部应用数据。

## 自定义资源目录

维护者可修改数据卷中的 `/data/content.json` 和 `/data/source.json`。离线维护时将 `source.json` 的 `url` 设为空字符串，随后重启容器。公开资源的去重和新增批次维护方式见 `maintenance/使用说明.txt`。

镜像只打包应用运行代码、前端与公开目录；不含飞牛私钥、证书请求、浏览器记录或网盘凭据。
