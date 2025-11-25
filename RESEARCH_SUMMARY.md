# Organization Entity Linking Expansion - Research Summary

## Current Baseline
- Splink-based entity linker using ROR and GRID identifiers
- ~107K disambiguated organizations (academic/research institutions)
- Flat structure with no hierarchical relationships

## Data Sources Evaluated

### 1. LEI/GLEIF (Recommended - Priority 1)
| Aspect | Details |
|--------|---------|
| **Coverage** | 2.4M+ legal entities |
| **Strength** | Financial institutions, public companies, pharma |
| **Relationships** | Direct parent, ultimate parent (via Level 2 data) |
| **Access** | Free bulk download + REST API |
| **Update Frequency** | Daily (Golden Copy), quarterly comprehensive |
| **Format** | XML, JSON, CSV |

**Key URLs:**
- API: https://api.gleif.org/api/v1/lei-records
- Bulk Download: https://www.gleif.org/en/lei-data/gleif-golden-copy/download-the-golden-copy
- Level 2 Data: ~595K relationship records

**Example API Call:**
```python
# Get LEI record
requests.get("https://api.gleif.org/api/v1/lei-records/765LHXWGK1KXCLTFYQ30")

# Search by name
requests.get("https://api.gleif.org/api/v1/lei-records?filter[entity.legalName]=Pfizer")

# Get parent relationships
requests.get("https://api.gleif.org/api/v1/lei-records/{lei}/direct-parent")
```

---

### 2. ROR (Already in Baseline)
| Aspect | Details |
|--------|---------|
| **Coverage** | 116K+ research organizations |
| **Strength** | Universities, research institutes, labs |
| **Relationships** | Parent, child, related, predecessor, successor |
| **Access** | Free API + bulk dump (CC0) |
| **Update Frequency** | Regular releases |

**Key Facts:**
- ~17K parent-child relationships
- ~1.8% of orgs have multiple parents
- Best for academic/research entities

---

### 3. Wikidata (Recommended - Priority 2)
| Aspect | Details |
|--------|---------|
| **Coverage** | Major organizations globally |
| **Strength** | Cross-domain, links to other identifiers |
| **Relationships** | P749 (parent), P355 (subsidiary), P127 (owned by) |
| **Access** | Free SPARQL endpoint |
| **Update Frequency** | Real-time (crowdsourced) |

**Key Properties:**
- `P749`: parent organization
- `P355`: subsidiary/child organization
- `P127`: owned by (can include ownership % via P1107)
- `P6782`: ROR ID (for cross-referencing)
- `P1278`: LEI

**Example SPARQL:**
```sparql
SELECT ?parent ?parentLabel ?subsidiary ?subsidiaryLabel WHERE {
  OPTIONAL { wd:Q212322 wdt:P749 ?parent . }
  OPTIONAL { wd:Q212322 wdt:P355 ?subsidiary . }
  SERVICE wikibase:label { bd:serviceParam wikibase:language "en". }
}
```

---

### 4. Crossref Funder Registry (Priority 3)
| Aspect | Details |
|--------|---------|
| **Coverage** | 30K+ funding organizations |
| **Strength** | Research funders, government agencies |
| **Relationships** | Explicit hierarchy in `hierarchy-names` field |
| **Access** | Free API + bulk download (CC0) |
| **Note** | Transitioning to ROR |

**API Endpoint:** `https://api.crossref.org/funders`

---

### 5. OpenCorporates (Supplementary)
| Aspect | Details |
|--------|---------|
| **Coverage** | 200M+ companies |
| **Strength** | US/UK/EU corporate registrations |
| **Access** | Rate-limited free API, commercial for bulk |
| **Limitation** | Scraping prohibited, bulk requires license |

---

### 6. SEC EDGAR (US Public Companies)
| Aspect | Details |
|--------|---------|
| **Coverage** | US public companies |
| **Strength** | Complete subsidiary lists with ownership % |
| **Source** | Exhibit 21 from 10-K filings |
| **Challenge** | Non-standardized format, requires parsing |

**Options:**
- Official SEC API (free): Raw filings only
- sec-api.io (commercial): Parsed Exhibit 21 in JSON
- CorpWatch API (free but unmaintained since 2010)

---

## Relationship Types Comparison

| Source | Ownership | Affiliation | Temporal | % Ownership |
|--------|-----------|-------------|----------|-------------|
| LEI/GLEIF | Yes | No | Limited | No |
| ROR | Yes | Yes | Yes (predecessor/successor) | No |
| Wikidata | Yes | Yes | Via qualifiers | Yes (P1107) |
| Crossref | Yes | No | No | No |
| SEC EDGAR | Yes | No | Yes | Yes |

---

## Recommended Integration Strategy

### Phase 1: Build Identifier Mapping
For each organization in baseline:
1. Search LEI by name -> get LEI code
2. Look up Wikidata via ROR ID (P6782)
3. Search Crossref Funder Registry for research orgs

### Phase 2: Import Relationship Data
1. Download LEI Level 2 bulk data (~600K relationships)
2. Query Wikidata P749/P355 for matched entities
3. Import existing ROR relationships

### Phase 3: Reconcile Conflicts
- When sources disagree on ownership %, prefer SEC > LEI > Wikidata
- Track relationship provenance
- Add temporal dimension for M&A events

### Phase 4: Extend Coverage
- Add entities from LEI not in ROR (primarily corporate)
- Add funding orgs from Crossref
- Use OpenCorporates for specific gaps only

---

## Key Trade-offs

| Decision | Option A | Option B |
|----------|----------|----------|
| **Breadth vs Depth** | More sources = better coverage | Fewer sources = cleaner data |
| **Academic vs Corporate** | ROR for universities | LEI for companies |
| **Ownership vs Affiliation** | LEI (legal only) | ROR (includes "related") |
| **Quality vs Coverage** | Wikidata (crowdsourced) | LEI (regulated, verified) |

---

## Coverage Expectations by Organization Type

| Org Type | ROR | LEI | Wikidata | Crossref |
|----------|-----|-----|----------|----------|
| Universities | High | Low | High | Medium |
| Pharma Companies | Low | High | High | Low |
| Research Hospitals | Medium | Medium | Medium | Low |
| Government Agencies | Medium | Low | High | High |
| NGOs/Foundations | Low | Low | Medium | High |
| Tech Companies | Low | Medium | High | Low |

---

## Exploratory Questions - Answers

1. **Coverage**: Start by sampling 100-500 orgs from your baseline and run the `analyze_coverage()` function

2. **Overlap**: LEI-ROR overlap is low (~5-10% estimated) because:
   - LEI is designed for financial/regulatory purposes
   - ROR is designed for research attribution
   - Universities rarely have LEIs; corporations rarely have RORs

3. **Relationship Types**:
   - Ownership = LEI, SEC, Wikidata P127
   - Affiliation = ROR "related", Wikidata P749 without ownership qualifier

4. **Temporal Handling**:
   - ROR has predecessor/successor for mergers
   - LEI has registration dates
   - SEC filings provide annual snapshots

5. **Conflict Resolution**: Create confidence hierarchy:
   - SEC EDGAR (legally required) > LEI (regulated) > Wikidata (crowdsourced)

6. **Inference**: Yes! If subsidiary shares parent's country/city, increase Splink match confidence

---

## Next Steps

1. Run the research notebook: `python research_org_entity_linking_expansion.py`
2. Download LEI Golden Copy Level 2 data
3. Sample 100 clinical trial sponsors and test matching rates
4. Build prototype graph with 3-5 example organization trees
5. Evaluate Splink feature additions for hierarchy-aware matching

---

## Sources

- [GLEIF API Documentation](https://documenter.getpostman.com/view/7679680/SVYrrxuU)
- [GLEIF Golden Copy Downloads](https://www.gleif.org/en/lei-data/gleif-golden-copy/download-the-golden-copy)
- [ROR Data Structure](https://ror.readme.io/docs/ror-data-structure)
- [ROR Relationships](https://ror.readme.io/docs/relationships)
- [Wikidata SPARQL Examples](https://www.wikidata.org/wiki/Wikidata:SPARQL_query_service/queries/examples)
- [Wikidata P749 (parent org)](https://www.wikidata.org/wiki/Property:P749)
- [Wikidata P355 (subsidiary)](https://www.wikidata.org/wiki/Property:P355)
- [Crossref Funder Registry](https://www.crossref.org/services/funder-registry/)
- [Crossref Funder API](https://www.crossref.org/documentation/funder-registry/funder-data-via-the-api/)
- [OpenCorporates API Reference](https://api.opencorporates.com/documentation/API-Reference)
- [SEC EDGAR APIs](https://www.sec.gov/search-filings/edgar-application-programming-interfaces)
- [sec-api.io Subsidiary API](https://sec-api.io/docs/subsidiary-api)
- [ClinicalTrials.gov API](https://clinicaltrials.gov/data-api/api)
