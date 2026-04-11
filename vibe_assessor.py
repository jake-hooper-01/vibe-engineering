#!/usr/bin/env python3
"""
Vibe Engineering — Website Vibe Assessor
Analyzes the vibe and usefulness of a potential client's website using Claude.
"""

import sys
import os
import argparse
import json
import re
from urllib.parse import urlparse, urljoin

import requests
from bs4 import BeautifulSoup
from dotenv import load_dotenv
from rich.console import Console
from rich.panel import Panel
from rich.rule import Rule
from rich.text import Text
import anthropic

load_dotenv()

console = Console()

SYSTEM_PROMPT = """You are a senior digital strategist and UX analyst at Vibe Engineering — a consultancy that assesses the vibe and business effectiveness of websites. You have deep expertise in:

- Brand personality and positioning
- UX/CRO (conversion rate optimisation)
- Content strategy and messaging hierarchy
- Audience profiling
- Digital marketing and trust signals
- B2B and B2C sales funnels

Your job is to produce a sharp, honest, and actionable "Vibe Assessment Report" for a potential client's website. You speak plainly and directly — no corporate waffle. You tell clients what's working, what's not, and what to fix.

Your assessments are structured, specific, and backed by evidence from the actual page content provided. You never make vague generalisations — always cite specific elements you observed (e.g. "the hero headline reads '...' which fails to communicate the core value proposition").

Format your report using clear markdown sections with emoji headers for readability."""


def fetch_website(url: str) -> dict:
    """Fetch and parse a website, extracting key signals for analysis."""
    if not url.startswith(("http://", "https://")):
        url = "https://" + url

    headers = {
        "User-Agent": (
            "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
            "AppleWebKit/537.36 (KHTML, like Gecko) "
            "Chrome/120.0.0.0 Safari/537.36"
        ),
        "Accept-Language": "en-GB,en;q=0.9",
        "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    }

    console.print(f"\n[dim]Fetching [cyan]{url}[/cyan]...[/dim]")

    try:
        response = requests.get(url, headers=headers, timeout=15, allow_redirects=True)
        response.raise_for_status()
    except requests.exceptions.SSLError:
        # Try without SSL verification as fallback
        response = requests.get(
            url, headers=headers, timeout=15, allow_redirects=True, verify=False
        )
    except requests.exceptions.ConnectionError as e:
        console.print(f"[red]Could not connect to {url}: {e}[/red]")
        sys.exit(1)
    except requests.exceptions.RequestException as e:
        console.print(f"[red]Failed to fetch {url}: {e}[/red]")
        sys.exit(1)

    final_url = response.url
    soup = BeautifulSoup(response.text, "lxml")

    # Remove noise elements
    for tag in soup.find_all(["script", "style", "noscript", "svg", "path"]):
        tag.decompose()

    signals = {
        "url": final_url,
        "domain": urlparse(final_url).netloc,
        "status_code": response.status_code,
        "page_title": "",
        "meta_description": "",
        "meta_keywords": "",
        "og_title": "",
        "og_description": "",
        "headings": [],
        "nav_items": [],
        "hero_text": "",
        "cta_texts": [],
        "body_text_sample": "",
        "footer_links": [],
        "contact_info": [],
        "trust_signals": [],
        "form_fields": [],
        "image_alts": [],
        "word_count": 0,
        "internal_links": 0,
        "external_links": 0,
    }

    # Title
    title_tag = soup.find("title")
    signals["page_title"] = title_tag.get_text(strip=True) if title_tag else ""

    # Meta tags
    for meta in soup.find_all("meta"):
        name = meta.get("name", "").lower()
        prop = meta.get("property", "").lower()
        content = meta.get("content", "")
        if name == "description":
            signals["meta_description"] = content[:300]
        elif name == "keywords":
            signals["meta_keywords"] = content[:200]
        elif prop == "og:title":
            signals["og_title"] = content[:150]
        elif prop == "og:description":
            signals["og_description"] = content[:300]

    # Headings hierarchy
    for level in ["h1", "h2", "h3"]:
        for tag in soup.find_all(level)[:8]:
            text = tag.get_text(strip=True)
            if text and len(text) > 2:
                signals["headings"].append(f"{level.upper()}: {text[:150]}")

    # Navigation items
    nav = soup.find("nav") or soup.find(attrs={"role": "navigation"})
    if nav:
        for a in nav.find_all("a", href=True)[:15]:
            text = a.get_text(strip=True)
            if text and len(text) > 1:
                signals["nav_items"].append(text[:60])

    # CTA buttons and prominent links
    cta_keywords = re.compile(
        r"(get|start|try|book|contact|sign|buy|order|request|download|learn|discover|explore|shop|join|register|schedule|demo|quote|free)",
        re.IGNORECASE,
    )
    for tag in soup.find_all(["button", "a"]):
        text = tag.get_text(strip=True)
        classes = " ".join(tag.get("class", []))
        is_cta = (
            cta_keywords.search(text)
            or "btn" in classes.lower()
            or "button" in classes.lower()
            or "cta" in classes.lower()
        )
        if is_cta and text and len(text) > 2:
            signals["cta_texts"].append(text[:80])
            if len(signals["cta_texts"]) >= 10:
                break

    # Hero / above-fold text (first major content block)
    hero_candidates = soup.find_all(
        ["section", "div"],
        class_=re.compile(r"hero|banner|jumbotron|splash|intro|header", re.IGNORECASE),
    )
    if hero_candidates:
        signals["hero_text"] = hero_candidates[0].get_text(separator=" ", strip=True)[:500]
    elif soup.find("main"):
        signals["hero_text"] = soup.find("main").get_text(separator=" ", strip=True)[:500]

    # Trust signals
    trust_keywords = re.compile(
        r"(award|certif|accredit|partner|trusted|guarantee|review|testimonial|client|year.{0,10}experience|ISO|member|association|press|featured)",
        re.IGNORECASE,
    )
    for tag in soup.find_all(["p", "div", "li", "span"]):
        text = tag.get_text(strip=True)
        if trust_keywords.search(text) and 10 < len(text) < 200:
            signals["trust_signals"].append(text[:150])
            if len(signals["trust_signals"]) >= 8:
                break

    # Form fields (shows lead gen approach)
    for form in soup.find_all("form"):
        for inp in form.find_all(["input", "textarea", "select"]):
            label = inp.get("placeholder") or inp.get("name") or inp.get("id") or ""
            if label and label.lower() not in ["submit", "button", "search"]:
                signals["form_fields"].append(label[:50])
                if len(signals["form_fields"]) >= 8:
                    break

    # Contact info
    contact_pattern = re.compile(
        r"(\+?[\d\s\-\(\)]{8,15}|[\w\.\-]+@[\w\.\-]+\.\w+)", re.IGNORECASE
    )
    body_text = soup.get_text(separator=" ")
    contacts = contact_pattern.findall(body_text[:3000])
    signals["contact_info"] = list(set(contacts[:5]))

    # Image alt texts (signals visual content strategy)
    for img in soup.find_all("img", alt=True)[:10]:
        alt = img["alt"].strip()
        if alt and len(alt) > 3:
            signals["image_alts"].append(alt[:80])

    # Footer links
    footer = soup.find("footer")
    if footer:
        for a in footer.find_all("a", href=True)[:12]:
            text = a.get_text(strip=True)
            if text and len(text) > 1:
                signals["footer_links"].append(text[:60])

    # Body text sample (first 1500 chars of readable content)
    all_text = " ".join(body_text.split())
    signals["body_text_sample"] = all_text[:2000]
    signals["word_count"] = len(all_text.split())

    # Link counts
    base_domain = urlparse(final_url).netloc
    for a in soup.find_all("a", href=True):
        href = a["href"]
        if href.startswith("http"):
            if base_domain in href:
                signals["internal_links"] += 1
            else:
                signals["external_links"] += 1

    # Deduplicate lists
    signals["cta_texts"] = list(dict.fromkeys(signals["cta_texts"]))
    signals["trust_signals"] = list(dict.fromkeys(signals["trust_signals"]))
    signals["nav_items"] = list(dict.fromkeys(signals["nav_items"]))

    return signals


def build_analysis_prompt(signals: dict) -> str:
    """Build the analysis prompt from extracted page signals."""
    return f"""Please produce a comprehensive Vibe Assessment Report for the following website.

## Website: {signals['url']}

### Page Signals Extracted

**Title:** {signals['page_title'] or 'Not found'}
**Meta Description:** {signals['meta_description'] or 'Not set'}
**OG Title:** {signals['og_title'] or 'Not set'}
**OG Description:** {signals['og_description'] or 'Not set'}

**Heading Hierarchy:**
{chr(10).join(signals['headings']) if signals['headings'] else 'No headings found'}

**Navigation Items:**
{', '.join(signals['nav_items']) if signals['nav_items'] else 'Could not extract nav'}

**Hero / Above-Fold Text:**
{signals['hero_text'] or 'Could not extract'}

**CTA Buttons & Links Found:**
{', '.join(signals['cta_texts']) if signals['cta_texts'] else 'None detected'}

**Trust Signals Detected:**
{chr(10).join('- ' + t for t in signals['trust_signals']) if signals['trust_signals'] else 'None detected'}

**Form Fields (lead gen):**
{', '.join(signals['form_fields']) if signals['form_fields'] else 'No forms found'}

**Footer Links:**
{', '.join(signals['footer_links']) if signals['footer_links'] else 'None'}

**Image Alt Texts (sample):**
{', '.join(signals['image_alts']) if signals['image_alts'] else 'None'}

**Body Text Sample (first ~500 words):**
{signals['body_text_sample'][:1500] if signals['body_text_sample'] else 'Could not extract'}

**Site Stats:**
- Estimated word count: {signals['word_count']}
- Internal links: {signals['internal_links']}
- External links: {signals['external_links']}

---

## Your Task

Produce a detailed Vibe Assessment Report with the following sections:

### 🎯 TL;DR
One punchy paragraph summarising the overall vibe and your headline verdict.

### 📊 Scores (rate each /10)
- **Overall Vibe:** /10
- **First Impression:** /10
- **Messaging Clarity:** /10
- **Trust & Credibility:** /10
- **UX & Navigation:** /10
- **Call-to-Action Effectiveness:** /10
- **Usefulness to Visitor:** /10
- **Client Potential (as our client):** /10

### 🎨 Brand Personality
What personality does this brand project? (e.g. corporate, friendly, premium, scrappy, etc.)
What emotions does the site evoke? Who is the "voice" of this brand?

### 👥 Target Audience
Who is this site speaking to? Demographics, psychographics, pain points being addressed.
Is the messaging well-matched to the likely audience?

### 💬 Messaging & Value Proposition
Analyse the clarity of their core offer. What problem do they solve? Is the headline compelling?
Quote specific copy that works or doesn't work.

### ✅ What's Working
Top 3-4 things this site does well. Be specific with evidence.

### 🚧 What Needs Work
Top 3-4 issues or missed opportunities. Be specific — name the exact problem.

### 🔮 Strategic Recommendations
3-4 concrete, prioritised actions they should take to improve the site's vibe and conversion potential.

### 🤝 Client Fit Assessment
Would this business be a good client for Vibe Engineering?
- What services would they need most?
- What's the likely budget/sophistication level?
- What are the red flags or green flags?
- Recommended approach for pitching to them.

---
Be direct, specific, and avoid vague statements. Quote actual content from the page where relevant."""


def run_assessment(url: str) -> None:
    """Main assessment pipeline."""
    api_key = os.environ.get("ANTHROPIC_API_KEY")
    if not api_key:
        console.print(
            "[red]Error: ANTHROPIC_API_KEY not set. "
            "Copy .env.example to .env and add your key.[/red]"
        )
        sys.exit(1)

    client = anthropic.Anthropic(api_key=api_key)

    # Step 1: Fetch website
    with console.status("[bold cyan]Scanning website...[/bold cyan]", spinner="dots"):
        signals = fetch_website(url)

    console.print(
        Panel.fit(
            f"[green]✓[/green] Fetched [cyan]{signals['domain']}[/cyan]\n"
            f"  Words: [yellow]{signals['word_count']:,}[/yellow] | "
            f"CTAs: [yellow]{len(signals['cta_texts'])}[/yellow] | "
            f"Trust signals: [yellow]{len(signals['trust_signals'])}[/yellow]",
            title="[bold]Website Scanned[/bold]",
            border_style="green",
        )
    )

    # Step 2: Build prompt
    analysis_prompt = build_analysis_prompt(signals)

    # Step 3: Run Claude analysis with streaming
    console.print()
    console.print(Rule("[bold magenta]Vibe Engineering Assessment[/bold magenta]"))
    console.print(
        f"[dim]Analysing {signals['domain']} with Claude Opus 4.6...[/dim]\n"
    )

    with client.messages.stream(
        model="claude-opus-4-6",
        max_tokens=4096,
        thinking={"type": "adaptive"},
        system=[
            {
                "type": "text",
                "text": SYSTEM_PROMPT,
                "cache_control": {"type": "ephemeral"},
            }
        ],
        messages=[{"role": "user", "content": analysis_prompt}],
    ) as stream:
        thinking_shown = False
        for event in stream:
            if event.type == "content_block_start":
                if event.content_block.type == "thinking" and not thinking_shown:
                    console.print("[dim italic]Analysing...[/dim italic]")
                    thinking_shown = True
            elif event.type == "content_block_delta":
                if event.delta.type == "text_delta":
                    console.print(event.delta.text, end="", markup=False)

    console.print("\n")
    console.print(Rule("[bold magenta]End of Assessment[/bold magenta]"))
    console.print(
        f"\n[dim]Assessment complete for [cyan]{signals['domain']}[/cyan][/dim]"
    )

    # Usage summary
    final = stream.get_final_message()
    usage = final.usage
    console.print(
        f"[dim]Tokens — input: {usage.input_tokens:,} | "
        f"output: {usage.output_tokens:,} | "
        f"cache read: {usage.cache_read_input_tokens:,}[/dim]\n"
    )


def main():
    parser = argparse.ArgumentParser(
        description="Vibe Engineering — Website Vibe Assessor",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="""
Examples:
  python vibe_assessor.py https://example.com
  python vibe_assessor.py acme-corp.co.uk
  python vibe_assessor.py https://competitor.com
        """,
    )
    parser.add_argument(
        "url",
        help="URL of the website to assess (https:// prefix optional)",
    )
    args = parser.parse_args()

    console.print()
    console.print(
        Panel.fit(
            "[bold magenta]Vibe Engineering[/bold magenta]\n"
            "[dim]Website Vibe & Usefulness Assessor[/dim]",
            border_style="magenta",
        )
    )

    run_assessment(args.url)


if __name__ == "__main__":
    main()
