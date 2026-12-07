# 光鸭资源

免注册的资源发现与分享目录，支持分类浏览、关键词搜索、Markdown 介绍和一键复制分享链接。

提供影视、剧集、动漫、综艺、纪录片、音乐和资源集板块。资源目录通过 GitHub 更新，微云提供备用数据源。

## Docker 部署

下载本仓库的 [docker-compose.yml](docker-compose.yml)，运行：

```sh
docker compose pull
docker compose up -d
```

打开 `http://设备IP:9867/`。镜像支持 Linux amd64 和 arm64。源码构建、端口与数据卷配置见 [Docker 部署说明](DOCKER.md)。

## 资源维护

应用请求 [完整目录](content.json)，各帖子保存在 `catalog/`。添加前使用 [资源检索表](maintenance/资源检索表.html) 或 `maintenance/catalog_tools.py` 检索去重。维护说明见 [使用说明](maintenance/使用说明.txt)，目录结构见 [CATALOG.md](CATALOG.md)。

本仓库保存公开目录与应用运行代码，资源文件保存在光鸭云盘。
