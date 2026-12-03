from pathlib import Path
import re
R=Path(__file__).resolve().parent
html=(R/'index.html').read_text()
html=re.sub(r'<meta http-equiv="Content-Security-Policy"[^>]+>','',html)
html=html.replace('<link rel="manifest" href="./manifest.webmanifest">','')
html=html.replace('<link rel="icon" type="image/svg+xml" href="./assets/icon.svg">','')
html=html.replace('<link rel="stylesheet" href="./assets/nexus.css">','<style>'+(R/'assets/nexus.css').read_text()+'</style>')
html=html.replace('<script defer src="./assets/seed.js"></script>','')
html=html.replace('<script defer src="./assets/migration.js"></script>','')
html=html.replace('<script defer src="./assets/site_parity.js"></script>','')
html=html.replace('<script defer src="./assets/app.js"></script>','')
html=html.replace('</body>','<script>'+(R/'assets/seed.js').read_text()+'</script><script>'+(R/'assets/migration.js').read_text()+'</script><script>'+(R/'assets/site_parity.js').read_text()+'</script><script>'+(R/'assets/app.js').read_text()+'</script></body>')
(R/'KERNEL-Nexus-v4-standalone.html').write_text(html)
print('Standalone', len(html), 'bytes')
