# Knock 诊断反馈 Worker

Cloudflare Worker，用于接收用户主动提交的 Knock 诊断 ZIP。服务没有公开读取或下载接口；诊断文件存入私有 R2 bucket，并按 14 天对象生命周期策略自动清理。

## HTTP 接口

- `GET /health`：返回服务状态与 `multipart-v1` 协议标识（`service: "knock-feedback-upload"`）。
- `POST /api/feedback`：接受 `multipart/form-data`，必须带 `X-Knock-Consent: 1`。
- 必填字段：`file`（ZIP）、`version`、`requestId`（UUID v4）；选填字段：`description`（≤300 字）、`email`。
- 限制：ZIP 上限 16 MiB；单 IP 哈希限流 2 次/分钟、全局限流 4 次/分钟；桶软配额 1 GiB / 1000 对象。
- 幂等性：相同 `requestId` + 相同文件 SHA-256 可安全重试并返回原回执；同 ID 不同内容返回 `409`。

## 数据与隐私边界

- Worker 不解压诊断包，只做 ZIP 文件头与 EOCD 结构检查，直接写入私有 `incoming/<feedbackId>.zip`。
- 请求要求用户明确勾选同意；邮箱和描述均为选填，保存于私有 R2 对象的 `customMetadata` 中。
- 日志仅记录固定字段（路由、方法、HTTP 状态、原因码），绝不记录明文 IP、请求头、文件名、邮箱、描述或 ZIP 内容。

## 部署说明

公开配置 `wrangler.jsonc` 中的 `YOUR_*` 占位符须替换为部署者自己的私有 R2 桶名与限流命名空间 ID（可复制为本地未跟踪的 `wrangler.local.jsonc` 部署，勿提交凭据或账户绑定值）。
