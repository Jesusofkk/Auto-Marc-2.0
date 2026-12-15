const views = document.querySelector(".switch");
const buttons = views.querySelectorAll("button");
views.hidden = false;
for (const button of buttons) {
  button.addEventListener("click", () => {
    for (const tab of buttons) {
      const active = tab === button;
      tab.setAttribute("aria-pressed", String(active));
      document.getElementById(tab.getAttribute("aria-controls")).hidden = !active;
    }
  });
}

async function loadDownloads() {
  const repo = "Jesusofkk/Auto-Marc-2.0";
  const response = await fetch(`https://api.github.com/repos/${repo}/releases/latest`);
  if (!response.ok) return;
  const { tag_name: tag, assets } = await response.json();
  if (!/^v\d+\.\d+\.\d+$/.test(tag)) return;

  const base = `AutoMARC-${tag.slice(1)}-windows-x64`;
  const names = { exe: `${base}.exe`, zip: `${base}.zip`, sha: "SHA256SUMS.txt" };
  document.getElementById("version").textContent = tag;
  for (const link of document.querySelectorAll("[data-asset]")) {
    const name = names[link.dataset.asset];
    const asset = assets.find(file => file.name === name);
    if (asset?.browser_download_url === `https://github.com/${repo}/releases/download/${tag}/${name}`) {
      link.href = asset.browser_download_url;
    }
  }
}

// Sem rede ou com limite da API, os links do HTML continuam levando à última versão.
loadDownloads().catch(() => {});
