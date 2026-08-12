# oversea-demand-mining

海外需求挖掘的数据采集与收入量级估算 Codex skill。

它提供 Similarweb 词量与词族采集、Web.Cafe KD 查询、收银台入站来源分析、Freelancer/Guru/PeoplePerHour 付费任务采集、验证码识别与分层降级，以及 AdSense 收入量级换算。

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

