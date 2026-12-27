# 1. 离线打包（开发机）
python -m cloud_simulator.gen_chassis_manifest \
    roto_sales_chassis_app_v1.0.3.bin \
    --base-url https://cdn.prod.com/ota/chassis

# 2. 产出两个文件，一起交给云端后台
#    roto_sales_chassis_app_v1.0.3.bin
#    manifest-chassis-v1.0.3.json

# 3. 云端后台：上传 .bin 到 OSS + 入库 manifest（审批后上线）

# 4. Web UI 下拉框自动出现 v1.0.3（poll 扫描到新 manifest）

`--base-url` 是**固件将来要被 RK 车端下载的那个 URL 的前缀**。

## 它的作用

离线打包时，脚本会把这个 base_url 拼上文件名，写进 manifest 的 `firmware_url` 字段：

```
--base-url https://cdn.prod.com/ota/chassis
              +
   文件名 roto_sales_chassis_app_v1.0.3.bin
              ↓
manifest 里的 firmware_url = https://cdn.prod.com/ota/chassis/roto_sales_chassis_app_v1.0.3.bin
```

之后云端下发 OTA 时，车端收到的 payload 里 `firmware_url` 就是这个地址，RK 会用 curl 去这个地址下载固件。

## 为什么要现在填这个 URL

因为**签名是对固件内容签的，不是对 URL 签的**——URL 只是个"告示牌"，告诉车端去哪里取固件。但一旦签名完、manifest 定稿，URL 就写死了，后面不能改（改了 URL 等于换地方取固件，虽然签名还有效，但发布记录要对得上）。

所以打包时就要想好：这个固件将来放哪台服务器上。

## 三种环境的不同填法

| 环境 | --base-url 填什么 | 实际下载地址 |
|---|---|---|
| **你现在本地联调** | `http://192.168.0.80:8000`（PC 的局域网 IP） | `http://192.168.0.80:8000/roto_sales_chassis_app_v1.0.2.bin` |
| **内网测试服务器** | `http://192.168.1.100:9000/firmware` | `http://192.168.1.100:9000/firmware/roto_sales_chassis_app_v1.0.3.bin` |
| **生产环境** | `https://cdn.prod.com/ota/chassis`（真实 CDN/OSS 域名） | `https://cdn.prod.com/ota/chassis/roto_sales_chassis_app_v1.0.3.bin` |

## `https://cdn.prod.com/ota/chassis` 只是个示例

那是我写的**占位示例**，不是真实存在的服务器。你的生产环境应该换成：
- 你们公司的 OSS  bucket（如 `https://roto-cart.oss-cn-hangzhou.aliyuncs.com/ota/chassis`）
- 或 CDN 加速域名
- 或云端后台自己的文件服务地址

## 关键注意点

1. **URL 必须车端能访问到**：RK 通过 4G 联网，填的地址必须公网可达（联调时填 PC 局域网 IP 是因为 RK 和 PC 在同一 WiFi 下）。

2. **manifest 里写死了，想改要重新打包**：如果今天用 `http://192.168.0.80:8000` 打包，明天要上生产，就得用生产 URL 重新跑一次 `gen_chassis_manifest.py`（签名结果不变，但 firmware_url 变了）。

3. **你现在不用管生产 URL**：联调阶段继续用 `--base-url http://192.168.0.80:8000` 就行，等真上生产时再重新打包一次。

一句话：**`--base-url` 就是"告诉车端固件放在哪下载"的地址前缀，联调填 PC 的 IP，生产填真实 CDN 域名。**