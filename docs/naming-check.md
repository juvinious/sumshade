# Sumshade naming check

**2026-12-15 (UTC): No obvious collision found in this cursory GitHub repository search.** The `Sumshade` query returned zero results. The three spelling variants returned the same five repositories; none had a matching name or appeared to be a calculator based on the returned metadata.

## Queries and access

Used unauthenticated GET requests to GitHub's public REST repository-search endpoint. Only search-result metadata was inspected; no repository pages, code, or files were opened. No credentials were used, and nothing was changed remotely.

| Query as sent | Request URL | Access and results |
| --- | --- | --- |
| `Sumshade` | <https://api.github.com/search/repositories?q=Sumshade> | HTTP 200; 0 of 0 returned |
| `"Sum Shade"` | <https://api.github.com/search/repositories?q=%22Sum%20Shade%22> | HTTP 200; 5 of 5 returned |
| `"Sum-Shade"` | <https://api.github.com/search/repositories?q=%22Sum-Shade%22> | HTTP 200; 5 of 5 returned |
| `"Sum_Shade"` | <https://api.github.com/search/repositories?q=%22Sum_Shade%22> | HTTP 200; 5 of 5 returned |

All four requests had curl exit status `0` and GitHub reported `incomplete_results=false`. The first page contained the reported total in each response. No access or rate-limit error was observed.

## Returned near hits

| Repository | Why it does not look like an obvious collision |
| --- | --- |
| `gam0022/UnityBibleR5Summer-ShaderGraphTutorial` | Different name; the description identifies a Unity Shader Graph tutorial sample project. |
| `GamesofDev/SummerShaders` | The name is “Summer Shaders,” not “Sumshade”; the description is about graphics effects and water. |
| `packyy30/SummerShadeLoft` | The closest-looking name, but it reads “Summer Shade Loft,” not any of the queried spellings. There is no description, so its purpose was not verified. |
| `Mysteryin/flight-mod-shader` | Different name; “sum shaders” appears in the description of shader work. |
| `a-spectrum/godot-magical-summon-shader` | Different name; the name suggests a Godot shader. There is no description to confirm the purpose. |

## Limits

GitHub search is indexed and can match words or punctuation differently than a literal name comparison, as the identical variant result sets illustrate. This was a snapshot of public repository search only. It did not check private or unindexed repositories, other hosting sites, package registries, domains, or trademarks. It is not proof of name availability or legal clearance.

## Reproduction and observed output

Exact command used. It prints the HTTP status, curl exit status, GitHub result counts, and the returned repository names, URLs, and descriptions.

```sh
python3 - <<'PY'
import json
import subprocess
from urllib.parse import quote

for query in ('Sumshade', '"Sum Shade"', '"Sum-Shade"', '"Sum_Shade"'):
    url = 'https://api.github.com/search/repositories?q=' + quote(query, safe='')
    args = ['curl', '-q', '-sS', '--connect-timeout', '10', '--max-time', '20',
            '-H', 'Accept: application/vnd.github+json',
            '-w', '\nHTTP %{http_code}\n', url]
    result = subprocess.run(args, capture_output=True, text=True)
    body, _, status = result.stdout.rstrip('\n').rpartition('\n')
    print(f'{query} | {url} | curl exit {result.returncode} | {status}')
    if result.stderr:
        print(result.stderr.rstrip())
    if not body:
        print('(empty body)')
        continue
    try:
        data = json.loads(body)
    except json.JSONDecodeError:
        print(repr(body[:500]))
        continue
    if 'items' not in data:
        print(json.dumps(data, ensure_ascii=False))
        continue
    print(f"total_count={data.get('total_count')} incomplete_results={data.get('incomplete_results')} items_on_page={len(data['items'])}")
    for item in data['items']:
        print(json.dumps({key: item.get(key) for key in ('full_name', 'html_url', 'description')}, ensure_ascii=False))
PY
```

```text
Sumshade | https://api.github.com/search/repositories?q=Sumshade | curl exit 0 | HTTP 200
total_count=0 incomplete_results=False items_on_page=0
"Sum Shade" | https://api.github.com/search/repositories?q=%22Sum%20Shade%22 | curl exit 0 | HTTP 200
total_count=5 incomplete_results=False items_on_page=5
{"full_name": "gam0022/UnityBibleR5Summer-ShaderGraphTutorial", "html_url": "https://github.com/gam0022/UnityBibleR5Summer-ShaderGraphTutorial", "description": "Unityバイブル R5夏号のSECTION01「Shader Graphの基本操作から発展的なテクニックまで」のサンプルプロジェクト"}
{"full_name": "GamesofDev/SummerShaders", "html_url": "https://github.com/GamesofDev/SummerShaders", "description": "Summer Shaders – Summer vibes with emissive effects and blue-toned water."}
{"full_name": "packyy30/SummerShadeLoft", "html_url": "https://github.com/packyy30/SummerShadeLoft", "description": null}
{"full_name": "Mysteryin/flight-mod-shader", "html_url": "https://github.com/Mysteryin/flight-mod-shader", "description": "sum shaders i've been working on"}
{"full_name": "a-spectrum/godot-magical-summon-shader", "html_url": "https://github.com/a-spectrum/godot-magical-summon-shader", "description": null}
"Sum-Shade" | https://api.github.com/search/repositories?q=%22Sum-Shade%22 | curl exit 0 | HTTP 200
total_count=5 incomplete_results=False items_on_page=5
{"full_name": "gam0022/UnityBibleR5Summer-ShaderGraphTutorial", "html_url": "https://github.com/gam0022/UnityBibleR5Summer-ShaderGraphTutorial", "description": "Unityバイブル R5夏号のSECTION01「Shader Graphの基本操作から発展的なテクニックまで」のサンプルプロジェクト"}
{"full_name": "GamesofDev/SummerShaders", "html_url": "https://github.com/GamesofDev/SummerShaders", "description": "Summer Shaders – Summer vibes with emissive effects and blue-toned water."}
{"full_name": "packyy30/SummerShadeLoft", "html_url": "https://github.com/packyy30/SummerShadeLoft", "description": null}
{"full_name": "Mysteryin/flight-mod-shader", "html_url": "https://github.com/Mysteryin/flight-mod-shader", "description": "sum shaders i've been working on"}
{"full_name": "a-spectrum/godot-magical-summon-shader", "html_url": "https://github.com/a-spectrum/godot-magical-summon-shader", "description": null}
"Sum_Shade" | https://api.github.com/search/repositories?q=%22Sum_Shade%22 | curl exit 0 | HTTP 200
total_count=5 incomplete_results=False items_on_page=5
{"full_name": "gam0022/UnityBibleR5Summer-ShaderGraphTutorial", "html_url": "https://github.com/gam0022/UnityBibleR5Summer-ShaderGraphTutorial", "description": "Unityバイブル R5夏号のSECTION01「Shader Graphの基本操作から発展的なテクニックまで」のサンプルプロジェクト"}
{"full_name": "GamesofDev/SummerShaders", "html_url": "https://github.com/GamesofDev/SummerShaders", "description": "Summer Shaders – Summer vibes with emissive effects and blue-toned water."}
{"full_name": "packyy30/SummerShadeLoft", "html_url": "https://github.com/packyy30/SummerShadeLoft", "description": null}
{"full_name": "Mysteryin/flight-mod-shader", "html_url": "https://github.com/Mysteryin/flight-mod-shader", "description": "sum shaders i've been working on"}
{"full_name": "a-spectrum/godot-magical-summon-shader", "html_url": "https://github.com/a-spectrum/godot-magical-summon-shader", "description": null}
```
