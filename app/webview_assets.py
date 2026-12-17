"""Canonical image assets injected into WebView2 pages.

The design HTML embeds old copies of the pet avatar.  Those copies have a dark
edge and ignore user-updated SysAtlas artwork.  Every live window that shows
the pet avatar receives the canonical SysAtlas files instead.
"""
from __future__ import annotations

import base64
import json
from pathlib import Path

from .paths import system_atlas_dir


def _data_url(path: Path) -> str:
    try:
        return "data:image/png;base64," + base64.b64encode(
            path.read_bytes()).decode("ascii")
    except OSError:
        return ""


def inject_canonical_assets(webui, window_id: str, *, brand: bool = True) -> None:
    """Replace embedded pet avatars in ``window_id`` with SysAtlas artwork.

    ``chat-live.html`` copies the avatar source captured at page load when it
    renders later messages, so a MutationObserver keeps newly inserted pet
    avatars in sync as well.  The bubble-copy preview uses a CSS background
    (.pet-demo-head) rather than an <img>, so that is replaced via a style tag.
    """
    try:
        atlas = system_atlas_dir()
        avatar_path = atlas / "全图标库" / "PC" / "avatar.png"
        brand_path = atlas / "全图标库" / "图标" / "icon.png"
        avatar = _data_url(avatar_path) if avatar_path.is_file() else ""
        icon = _data_url(brand_path) if brand_path.is_file() else ""
        if not avatar and not icon:
            return
        parts = ["(()=>{const av=" + json.dumps(avatar) +
                 ";const ic=" + json.dumps(icon) + ";"]
        if avatar:
            parts.append(
                "window.__dshAvatarSrc=av;"
                "const avatarTargets="
                "'.profile .avatar,.chat-profile .avatar,.msg.pet .avatar,"
                ".about-hero .avatar';"
                "const applyAvatars=()=>{"
                "  document.querySelectorAll(avatarTargets).forEach((box)=>{"
                "    let img=box.querySelector('img');"
                "    if(!img){box.innerHTML='';img=document.createElement('img');"
                "      img.alt='';box.appendChild(img);}"
                "    if(img.getAttribute('src')!==av)img.src=av;"
                "    img.alt='';"
                "    img.style.width='100%';img.style.height='100%';"
                "    img.style.display='block';img.style.objectFit='cover';"
                "  });"
                "  document.querySelectorAll('.msg.pet').forEach((row)=>{"
                "    if([...row.children].some((c)=>c.classList&&"
                "      c.classList.contains('avatar'))) return;"
                "    const box=document.createElement('div');"
                "    box.className='avatar';"
                "    const img=document.createElement('img');"
                "    img.src=av;img.alt='';"
                "    box.appendChild(img);"
                "    row.insertBefore(box,row.firstChild);"
                "  });"
                "  let css=document.getElementById('dsh-pet-avatar-css');"
                "  if(!css){css=document.createElement('style');"
                "    css.id='dsh-pet-avatar-css';document.head.appendChild(css);}"
                "  css.textContent='.pet-demo-head{background-image:url(\"'+av+'\")"
                "!important;background-size:cover!important;"
                "background-position:center!important;"
                "background-repeat:no-repeat!important;"
                "background-color:transparent!important}';"
                "};"
                "applyAvatars();"
                "if(!window.__dshAvatarObserver){"
                "  window.__dshAvatarObserver=new MutationObserver(applyAvatars);"
                "  window.__dshAvatarObserver.observe(document.body,"
                "    {childList:true,subtree:true});"
                "}"
            )
        if brand and icon:
            parts.append(
                "document.querySelectorAll('.brand-mark img').forEach("
                "img=>{img.src=ic;img.alt='';});"
            )
        parts.append("})();")
        webui.evaluate(window_id, "".join(parts))
    except Exception:
        pass
