# 1min-news-posterizer

*1min-news-posterizer* is a plug-in for [InkyPi](https://github.com/fatihak/InkyPi) that transforms newspaper headlines into an easy to read, stylized poster

**What it does:**

- **Taiwan & International News (RSS)** — Aggregates daily top stories from PTS (公視新聞), CNA (中央社), BBC Chinese (BBC 中文), Google News Taiwan/World, and Liberty Times (自由時報), or any custom RSS/Atom feed; AI picks the single most important story of the day and writes a Traditional Chinese headline & subhead
- **Front Page** — Also supports turning today’s main headline from 600+ global newspapers (Freedom Forum) into a stylized poster
- **What's your style?** — Includes 30+ built-in styles or vibes; add your own or delete existing ones from the UI  
- **AI Magic** — Requires a paid [1min.ai API](https://docs.1min.ai/docs/api/create-api-key) key to analyze the news and generate the final poster image

- **How It Works** 
    - Choose **Taiwan / International News (RSS)** (default) or a global newspaper front page
    - The plug-in fetches today's headlines (via RSS/Atom) or front page image
    - An AI model selects & summarizes the main headline + short blurb + visual scene
    - Using your selected style, the image model generates a clean poster layout 

## Models

The models are fixed; there is nothing to choose in the settings page. Everything goes through 1min.ai.

| Step | Model |
| --- | --- |
| Pick and summarize the headline | `gpt-6-luna`, then `gemini-3.1-flash-lite-preview` if that call fails |
| Draw the poster | `gpt-image-2.5-flare` |

To change them, edit `ANALYSIS_MODEL`, `ANALYSIS_FALLBACK_MODEL` and `IMAGE_MODEL` at the top of `min_news_posterizer/min_news_posterizer.py`. Settings saved by older versions (`imageModel`, `analysisModel`) are ignored.

### When a headline is refused

1min.ai moderates the text it is sent, and news about violent crime is often refused (`OPEN_AI_CONTENT_POLICY_VIOLATION`). Sending the same text again always gets the same answer, so it is never retried unchanged:

1. The headline list goes to `gpt-6-luna`, without the headlines it is already known to refuse (see below).
2. If it is refused anyway, the plug-in searches for the refused headlines (by splitting the list, at most 24 extra calls), logs each as `Refused headline: ...`, and chooses the poster from everything else.
3. Only if `gpt-6-luna` still gives no result (for example a timeout) does the list go to `gemini-3.1-flash-lite-preview`, with the same search if it refuses too.

Headlines found in step 2 are remembered per model (in `min_news_posterizer_refused_headlines.json` in the plugin image folder, which survives rebuilds). Later runs leave them out of the list before sending it, so the search is not repeated and one call is enough. A headline is matched by its text, not its position in the list, and is forgotten after 7 days; delete the file to reset it. A refused headline can no longer be chosen for the poster by that model.

The analysis prompt is deliberately short, because the headline list it carries is most of the cost of every call.

## Screenshot

![screenshot](https://github.com/tinganhsu/1min-news-posterizer/blob/main/min_news_posterizer/docs/Skater_Headline.jpg)

## Installation

### Install

Install the plugin using the InkyPi CLI, providing the plugin ID & GitHub repository URL:

```bash
inkypi plugin install min_news_posterizer git@github.com:tinganhsu/1min-news-posterizer.git
```
**Requirements**

- **1min.ai API** — You'll need a paid [1min.ai API](https://docs.1min.ai/docs/api/create-api-key) key to analyze the newspaper's front page and to generate an image. Add it to the InkyPi root `.env` file as `ONE_MIN_AI_API_KEY`.

- Put the API keys in the .env file in the Inky Pi root directory

## Development-status

- Speaking of vibes, this plug-in was 100% created using vibe- coding & a lot of yelling at ChatGPT.  An actual coder should take over the project to maintain it

- I've updated the newspaper list to include over 600 newspapers sourced from [freedom forum]( https://frontpages.freedomforum.org)

## License

This project is licensed under the GNU public License
