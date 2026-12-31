"""Domain explorer: one news domain in depth, then every domain compared across world regions."""
from __future__ import annotations

import altair as alt
import streamlit as st

import filters
import queries
import ui
from pulse.semantics import ontology as semantics
from queries import metric

f = filters.current()
names = filters.country_names()

st.title("Domain explorer")
ui.lesson("Semantic layer", "A domain such as Technology is not a column in GDELT: 3-semantics/domains.yaml maps raw GKG "
          "themes to domains, and the pipeline turns that mapping into gold.bridge_article_domain.")
ui.chips(f, names)

domain_info = semantics.domains()["domains"]
choices = queries.domain_list()
default = f.domains[0] if f.domains else choices[0]
domain = st.segmented_control("Domain", choices, default=default, key="dx_domain") or default
info = domain_info.get(domain, {})
st.markdown(f"<span style='color:{ui.DOMAIN_COLORS.get(domain, ui.NEUTRAL)}'>&#9632;</span> **{domain}**: "
            f"{info.get('description', '')}", unsafe_allow_html=True)
with st.expander("How the pipeline decides an article is about this domain"):
    st.write(f"An article joins **{domain}** when at least {info.get('min_hits', semantics.domains().get('min_hits', 1))} "
             "of its GKG themes match one of these patterns (SQL LIKE):")
    st.code("\n".join(info.get("themes", [])), language="text")
    if info.get("synonyms"):
        st.caption("Words the agents map to this domain: " + ", ".join(info["synonyms"]))

one = (domain,)                                              # look at ONE domain, keep every other sidebar filter
kpi = queries.articles(f, f"SELECT {metric('article_count')} AS articles, {metric('source_count')} AS sources, "
                          f"{metric('article_tone')} AS tone FROM fa", domains=one)
if kpi.articles[0] == 0:
    ui.empty(f"{domain} articles")
    st.stop()
k1, k2, k3 = st.columns(3, border=True)
k1.metric(f"{domain} articles", f"{int(kpi.articles[0]):,}")
k2.metric("Sources", f"{int(kpi.sources[0]):,}")
k3.metric("Average tone", f"{kpi.tone[0]:+.2f}")

left, right = st.columns(2)
with left:
    st.subheader("Trend")
    trend = queries.articles(f, f"SELECT published_date AS day, {metric('article_count')} AS articles, "
                                f"{metric('article_tone')} AS tone FROM fa GROUP BY 1 ORDER BY 1", domains=one)
    line = (alt.Chart(trend).mark_line(point=True, strokeWidth=2, color=ui.DOMAIN_COLORS.get(domain, ui.NEUTRAL))
            .encode(x=alt.X("day:T", title=None, axis=alt.Axis(format="%d %b")), y=alt.Y("articles:Q", title="Articles"),
                    tooltip=[alt.Tooltip("day:T", format="%d %b"), "articles", alt.Tooltip("tone:Q", format="+.2f")])
            .properties(height=280))
    st.altair_chart(line)
with right:
    st.subheader("Top countries")
    geo_where, geo_params = queries.scope_country_clause(f)
    top = queries.articles(f, f"""SELECT c.country_name AS country, {metric('article_count')} AS articles,
                                  {metric('article_tone')} AS tone
                                  FROM fa JOIN gold.bridge_article_country b USING (article_id)
                                  JOIN gold.dim_country c USING (country_fips)
                                  WHERE {geo_where} GROUP BY 1 ORDER BY 2 DESC LIMIT 12""", domains=one, extra=tuple(geo_params))
    bars = (alt.Chart(top).mark_bar(cornerRadiusEnd=4)
            .encode(x=alt.X("articles:Q", title="Articles"), y=alt.Y("country:N", sort="-x", title=None),
                    color=alt.Color("tone:Q", scale=ui.TONE_SCALE, title="Tone"),
                    tooltip=["country", "articles", alt.Tooltip("tone:Q", format="+.2f")])
            .properties(height=280))
    st.altair_chart(bars)
    st.caption("Bar colour = average tone: red negative, blue positive.")

st.subheader(f"Latest {domain} headlines")
heads = queries.articles(f, """SELECT fa.published_at, fa.title, fa.url, fa.source_name, fa.primary_domain, fa.tone,
                                      c.country_name
                               FROM fa LEFT JOIN gold.dim_country c ON c.country_fips = fa.primary_country_fips
                               ORDER BY fa.published_at DESC, fa.article_id LIMIT 30""", domains=one)
with st.container(height=420):
    ui.headline_cards(heads)

p1, p2 = st.columns(2)
for col, column, label in [(p1, "persons", "People"), (p2, "organizations", "Organisations")]:
    with col:
        st.subheader(f"{label} in {domain} news")
        df = queries.articles(f, f"""SELECT trim(name) AS name, {metric('article_count')} AS articles
                                     FROM fa, unnest(string_split(fa.{column}, ';')) AS t(name)
                                     WHERE trim(name) <> '' GROUP BY 1 ORDER BY 2 DESC, 1 LIMIT 12""", domains=one)
        df["name"] = df["name"].str.title()
        st.dataframe(df, hide_index=True, width="stretch")

# ----------------------------------------------------------------------------- region x domain heatmap
st.divider()
st.subheader("Compare domains across regions")
st.caption("Uses every filter except Scope, Countries and Domains, so the whole world is compared. "
           "Share = this domain's articles / all classified articles of the region.")
world = queries.Filters(start=f.start, end=f.end, keyword=f.keyword, sources=f.sources, tone=f.tone)
heat = queries.articles(world, f"""
    SELECT c.region, d.domain, {metric('article_count')} AS articles
    FROM fa JOIN gold.bridge_article_domain d USING (article_id)
    JOIN gold.bridge_article_country b USING (article_id) JOIN gold.dim_country c USING (country_fips)
    GROUP BY ALL""")
if heat.empty:
    ui.empty()
else:
    heat["share"] = heat.articles / heat.groupby("region").articles.transform("sum")
    measure = st.segmented_control("Show", ["Share of region", "Articles"], default="Share of region", key="dx_heat")
    measure = measure or "Share of region"                    # segmented controls can be un-clicked to None
    field = "share:Q" if measure == "Share of region" else "articles:Q"
    value = heat[field.split(":")[0]]
    heat["intensity"] = value / value.max()                   # dark cells get white labels so they stay readable
    grid = (alt.Chart(heat).mark_rect(stroke="white", strokeWidth=2)
            .encode(x=alt.X("domain:N", title=None, sort=list(ui.DOMAIN_COLORS), axis=alt.Axis(labelAngle=-30)),
                    y=alt.Y("region:N", title=None),
                    color=alt.Color(field, scale=alt.Scale(scheme=ui.SEQUENTIAL), title=measure),
                    tooltip=["region", "domain", alt.Tooltip("articles:Q", format=","), alt.Tooltip("share:Q", format=".0%")])
            .properties(height=320))
    labels = grid.mark_text(fontSize=11).encode(
        text=alt.Text("share:Q", format=".0%") if field == "share:Q" else alt.Text("articles:Q", format=","),
        color=alt.condition(alt.datum.intensity > 0.55, alt.value("white"), alt.value("#333")))
    st.altair_chart(grid + labels)
