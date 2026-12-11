# reel.py: make a reel from any YouTube video

Pulls a video's captions, has Claude pick the moments most useful to a business viewer, cleans up the cuts, and adds the reel to the site.

## One-time setup (Mac)

1. Open Terminal and go to your copy of this repo:
   `cd ~/path/to/middleground` (or `git clone https://github.com/PatDuffy8/middleground` first)
2. Install the two libraries:
   `pip3 install -r tools/requirements.txt`
3. Get an API key at console.anthropic.com (Settings, API keys) and add billing there.
4. Save the key for this Terminal window:
   `export ANTHROPIC_API_KEY="sk-ant-..."`
   To keep it for every window, add that line to `~/.zshrc`. Never put the key in the repo.

## Use

Preview only (changes nothing):

    python3 tools/reel.py https://www.youtube.com/watch?v=VIDEO_ID

Add it to the site:

    python3 tools/reel.py https://www.youtube.com/watch?v=VIDEO_ID --cat News --row "Fed meetings" --write
    git diff
    git commit -am "Add reel: <title>" && git push

| Option | What it does |
| --- | --- |
| `--cat` | Row on the Suggested tab: Business (default), News, Educational, Sports, ... |
| `--row` | Also add to a Markets row, e.g. "Fed meetings", "Leaders and investors" (a new name makes a new row) |
| `--count` | Number of moments (default: about one per 4.5 minutes, so 11 for a 50-minute video) |
| `--model` | Claude model to use (default claude-sonnet-5-5; claude-haiku-5-5 is cheaper) |
| `--write` | Add the reel to index.html instead of just printing it |

## Good to know

- The video needs captions. Most do; auto-generated ones work.
- Run it from your own computer. YouTube often blocks caption requests from cloud servers.
- YouTube's official API only lets owners download captions; this uses the common unofficial route. Government videos (Fed, Congress) are the safest to start with.
- Read the picks before you push. The preview shows each moment's score and why it was chosen.
- To redo a reel, delete its line from FEATURED in index.html and run the script again.
