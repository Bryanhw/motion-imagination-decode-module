# OpenBMI / Lee2019 许可证据（2026-12-03 核）

> 用途：给 T3 README、签字页和对外引用提供可复核的许可依据。  
> 结论：**数据集 CC0 1.0；论文 CC BY 4.0**。NEMAR 镜像页面另标 GPL-3.0，若从该镜像下载则按其页面条款执行。

## 一、数据集：CC0 1.0

- DOI：`10.5524/100542`
- 注册机构元数据：DataCite REST API
- 链接：https://api.datacite.org/dois/10.5524/100542
- 关键字段（2026-12-03 读取）：

```json
"rightsList": [{
  "rights": "Creative Commons Zero v1.0 Universal",
  "rightsUri": "https://creativecommons.org/publicdomain/zero/1.0/legalcode",
  "rightsIdentifier": "cc0-1.0",
  "rightsIdentifierScheme": "SPDX"
}]
```

## 二、论文：CC BY 4.0

- DOI：`10.1093/gigascience/giz002`
- 元数据：Crossref REST API
- 链接：https://api.crossref.org/works/10.1093/gigascience/giz002
- 关键字段（2026-12-03 读取）：

```json
"license": [{
  "URL": "http://creativecommons.org/licenses/by/4.0/",
  "content-version": "vor"
}]
```

## 三、NEMAR 镜像：GPL-3.0

- 页面：https://nemar.org/dataset/nm000338?v=v1.0.1
- 页面写 `License: GPL-3.0`。这是 NEMAR 镜像页面的条款，不是 GigaDB 数据 DOI 的许可元数据。
- 处理：**从 GigaDB / DataCite 引用数据时写 CC0 1.0；若从 NEMAR 镜像下载，按 NEMAR 页面条款执行。**

## 四、为什么之前写“待核实”

GigaDB 前端页面由 JS 渲染，直接抓 HTML 只能拿到空壳，读不到 License 字段；MOABB 写 CC0-1.0、NEMAR 写 GPL-3.0、论文写 CC BY 4.0，三处混在一起看像冲突。把“数据集 DOI 元数据”和“论文许可”分开后，冲突消失。

## 五、对外引用建议

```text
数据：Lee et al. (2019), GigaScience 8(5), giz002；数据 DOI 10.5524/100542（CC0 1.0）。
论文：CC BY 4.0。
```
