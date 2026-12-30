#!/bin/bash
# Setup do notebook do Samuel: espelho Devuan + Tailscale + SSH + ADB
# Feito pelo Muse em 2026-12-30. Pode rodar de novo sem problema.
set -u
echo "== 1/6 Trocando espelho quebrado pelo oficial do Devuan =="
sudo cp -a /etc/apt/sources.list /etc/apt/sources.list.bak 2>/dev/null
sudo sed -i 's|mirror.hootsoftware.com/devuan|deb.devuan.org|g' /etc/apt/sources.list 2>/dev/null
for f in /etc/apt/sources.list.d/*.list; do
  [ -e "$f" ] && sudo sed -i 's|mirror.hootsoftware.com/devuan|deb.devuan.org|g' "$f"
done

echo "== 2/6 Adicionando repositorio do Tailscale =="
sudo mkdir -p --mode=0755 /usr/share/keyrings
curl -4 -fsSL https://pkgs.tailscale.com/stable/debian/trixie.noarmor.gpg | sudo tee /usr/share/keyrings/tailscale-archive-keyring.gpg >/dev/null
curl -4 -fsSL https://pkgs.tailscale.com/stable/debian/trixie.tailscale-keyring.list | sudo tee /etc/apt/sources.list.d/tailscale.list >/dev/null

echo "== 3/6 Atualizando listas e instalando pacotes =="
sudo apt -o Acquire::ForceIPv4=true update
sudo apt -o Acquire::ForceIPv4=true install -y tailscale openssh-server adb

echo "== 4/6 Subindo o Tailscale =="
sudo mkdir -p /var/lib/tailscale /var/run/tailscale
if ! pgrep -x tailscaled >/dev/null; then
  sudo nohup tailscaled --state=/var/lib/tailscale/tailscaled.state --socket=/var/run/tailscale/tailscaled.sock > /tmp/tailscaled.log 2>&1 &
  sleep 3
fi
sudo tailscale up

echo "== 5/6 Chave SSH do Muse e servico SSH =="
mkdir -p ~/.ssh && chmod 700 ~/.ssh
grep -q "hatch" ~/.ssh/authorized_keys 2>/dev/null || echo 'ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIOqaDAKH1cG2RlEkdcODWzG/IJ1zkwbcLjFO32WggL9s hatch' >> ~/.ssh/authorized_keys
chmod 600 ~/.ssh/authorized_keys
sudo service ssh start || sudo /etc/init.d/ssh start

echo "== 6/6 Pronto! Manda isso pro Muse =="
echo "usuario: $(whoami)"
echo "tailscale: $(tailscale ip -4 2>/dev/null | head -1)"
echo "local: $(hostname -I)"
