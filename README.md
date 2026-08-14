# oversea-demand-mining

海外需求挖掘的数据采集与收入量级估算 Codex skill。

它提供 Similarweb 词量与词族采集、Web.Cafe KD 查询、收银台入站来源分析、陌生域名
title/description/H1 重筛与覆盖率台账、Freelancer/Guru/PeoplePerHour 付费任务采集、
验证码识别与分层降级，以及 AdSense 收入量级换算。

收银台入站只代表访问过托管结账页，不代表付款完成、订单数或商户收入；批量榜单可用
`scripts/enrich_domains.py` 补齐当前产品事实，无法判断的域名会保留为待人工确认。
数百至数千站的名单使用 `scripts/domain_pipeline.py`：完整输入自动分块，HTTP、浏览器复核
和模型事实粗分类逐批原子落盘；跨会话或中断后可继续，最终机械验证不重不漏。

```bash
python3 scripts/domain_pipeline.py run INPUT --run-dir ./runs/stripe \
  --signal-type hosted_checkout_referral_traffic --chunk-size 50
python3 scripts/domain_pipeline.py status ./runs/stripe
python3 scripts/domain_pipeline.py next ./runs/stripe --out /tmp/review-task.json
python3 scripts/domain_pipeline.py accept ./runs/stripe /tmp/review-result.json
python3 scripts/domain_pipeline.py check ./runs/stripe
```

完整使用说明、边界和命令见 [SKILL.md](./SKILL.md)。

## 安装

```bash
git clone https://github.com/glassesmonkey/oversea-demand-mining.git
mkdir -p ~/.codex/skills
ln -s "$(pwd)/oversea-demand-mining" ~/.codex/skills/oversea-demand-mining
```

也可以直接把仓库克隆到 `~/.codex/skills/oversea-demand-mining`。

## 配置

真实密钥保存在 skill 包外，不进入 Git：

```bash
mkdir -p ~/.config/oversea-demand-mining
cp config.example.toml ~/.config/oversea-demand-mining/config.toml
```

然后在 `~/.config/oversea-demand-mining/config.toml` 中填写 `web_cafe_kd_token`；`capsolver_api_key` 可以留空。

## 验证

```bash
python3 scripts/check_deps.py
python3 -m unittest discover -s tests -v
```
