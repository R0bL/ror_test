"""
================================================================================
Research Notebook: Expanding Organization Entity Linking Beyond ROR/GRID
================================================================================

This notebook explores data sources for expanding organization entity linking
to include:
- New organization types (companies, NGOs, hospitals)
- Ownership structures and hierarchies
- Additional identifiers for improved matching

Current Baseline (assumed):
- Splink-based entity linker using ROR and GRID identifiers
- ~107K disambiguated organizations (academic/research institutions)
- Flat structure with no hierarchical relationships

================================================================================
"""

import json
import requests
from typing import Optional, Dict, List, Any
from dataclasses import dataclass
from enum import Enum
import time

# =============================================================================
# SECTION 1: DATA SOURCE DEFINITIONS AND ACCESS PATTERNS
# =============================================================================

class RelationshipType(Enum):
    """Types of organizational relationships across data sources."""
    PARENT = "parent"                      # Legal parent (ownership control)
    CHILD = "child"                        # Legal subsidiary
    ULTIMATE_PARENT = "ultimate_parent"    # Top-level controlling entity
    RELATED = "related"                    # Affiliated but not ownership
    PREDECESSOR = "predecessor"            # Historical entity (merged/renamed)
    SUCCESSOR = "successor"                # Current entity after change
    FUNDER = "funder"                      # Funding relationship
    FUNDED_BY = "funded_by"                # Receives funding


@dataclass
class OrganizationRecord:
    """Unified organization record combining multiple data sources."""
    # Core identifiers
    name: str
    ror_id: Optional[str] = None
    grid_id: Optional[str] = None          # Deprecated but still useful
    lei: Optional[str] = None              # Legal Entity Identifier
    wikidata_id: Optional[str] = None      # e.g., Q212322
    opencorporates_url: Optional[str] = None
    crossref_funder_id: Optional[str] = None

    # Metadata
    country: Optional[str] = None
    org_type: Optional[str] = None         # company, university, hospital, ngo
    status: Optional[str] = None           # active, inactive, merged

    # Relationships (populated from multiple sources)
    relationships: List[Dict[str, Any]] = None

    def __post_init__(self):
        if self.relationships is None:
            self.relationships = []


# =============================================================================
# SECTION 2: LEI / GLEIF DATA SOURCE
# =============================================================================
"""
GLEIF (Global Legal Entity Identifier Foundation)
- 2.4M+ legal entities with LEI codes
- Free bulk download, quarterly updates
- Strong coverage: financial institutions, public companies, large corporations

Key Files:
- Level 1 (LEI Records): Entity identification data
- Level 2 (Relationship Records): Parent-subsidiary relationships

Download URLs:
- Golden Copy: https://www.gleif.org/en/lei-data/gleif-golden-copy/download-the-golden-copy
- Concatenated Files: https://www.gleif.org/en/lei-data/gleif-concatenated-file/download-the-concatenated-file

Level 2 Data Contains ~595K relationship records as of late 2024.
"""


def fetch_lei_record(lei: str) -> Optional[Dict]:
    """
    Fetch a single LEI record from the GLEIF API.

    Example:
        >>> record = fetch_lei_record("765LHXWGK1KXCLTFYQ30")  # Pfizer Inc
        >>> print(record['data']['attributes']['entity']['legalName']['name'])
        'PFIZER INC.'

    API Documentation: https://documenter.getpostman.com/view/7679680/SVYrrxuU
    """
    url = f"https://api.gleif.org/api/v1/lei-records/{lei}"
    headers = {"Accept": "application/vnd.api+json"}

    try:
        response = requests.get(url, headers=headers, timeout=30)
        response.raise_for_status()
        return response.json()
    except requests.RequestException as e:
        print(f"Error fetching LEI {lei}: {e}")
        return None


def fetch_lei_relationships(lei: str) -> Dict:
    """
    Fetch parent relationships for an LEI from GLEIF API.

    Returns both direct parent and ultimate parent if available.

    Relationship Types in GLEIF:
    - IS_DIRECTLY_CONSOLIDATED_BY: Direct parent (closest consolidating parent)
    - IS_ULTIMATELY_CONSOLIDATED_BY: Ultimate parent (most distant consolidating parent)

    Example:
        >>> rels = fetch_lei_relationships("5493000YKY1P9KF9J126")  # Pfizer subsidiary
        >>> for rel in rels.get('data', []):
        ...     print(rel['attributes']['relationship']['relationshipType'])
    """
    # Direct parent
    direct_url = f"https://api.gleif.org/api/v1/lei-records/{lei}/direct-parent"
    # Ultimate parent
    ultimate_url = f"https://api.gleif.org/api/v1/lei-records/{lei}/ultimate-parent"

    results = {"direct_parent": None, "ultimate_parent": None}

    try:
        direct_resp = requests.get(direct_url, timeout=30)
        if direct_resp.status_code == 200:
            results["direct_parent"] = direct_resp.json()
    except requests.RequestException:
        pass

    try:
        ultimate_resp = requests.get(ultimate_url, timeout=30)
        if ultimate_resp.status_code == 200:
            results["ultimate_parent"] = ultimate_resp.json()
    except requests.RequestException:
        pass

    return results


def search_lei_by_name(name: str, fuzzy: bool = True) -> List[Dict]:
    """
    Search GLEIF for entities by name.

    Useful for matching clinical trial sponsors to LEI records.

    Args:
        name: Organization name to search
        fuzzy: Enable fuzzy matching (recommended for variations)

    Example:
        >>> results = search_lei_by_name("Pfizer")
        >>> for r in results[:5]:
        ...     lei = r['attributes']['lei']
        ...     legal_name = r['attributes']['entity']['legalName']['name']
        ...     print(f"{lei}: {legal_name}")
    """
    base_url = "https://api.gleif.org/api/v1/lei-records"
    params = {
        "filter[entity.legalName]": name,
        "page[size]": 50
    }
    if fuzzy:
        params["filter[entity.legalName]"] = f"*{name}*"

    try:
        response = requests.get(base_url, params=params, timeout=30)
        response.raise_for_status()
        return response.json().get('data', [])
    except requests.RequestException as e:
        print(f"Error searching LEI: {e}")
        return []


# Bulk download parsing (for offline analysis)
LEI_BULK_DOWNLOAD_URLS = {
    "level1_golden_copy": "https://goldencopy.gleif.org/api/v2/golden-copies/publishes/latest",
    "level2_rr_golden_copy": "https://goldencopy.gleif.org/api/v2/golden-copies/publishes/rr/latest",
    "concatenated_level1": "https://leidata-preview.gleif.org/storage/golden-copy-files/2024/11/25/1884299/20241125-gleif-concatenated-file-lei2.json.zip",
    "concatenated_level2": "https://leidata-preview.gleif.org/storage/golden-copy-files/2024/11/25/1884299/20241125-gleif-concatenated-file-rr.json.zip"
}


# =============================================================================
# SECTION 3: ROR (Research Organization Registry)
# =============================================================================
"""
ROR - The authoritative source for research organization identifiers
- 116K+ organizations (research institutions, universities, labs)
- Free API and bulk data (CC0 license)
- Includes hierarchy (parent/child) and lateral relationships

Relationship Types in ROR:
- parent: Legal parent organization
- child: Child organization (subsidiary, institute, lab)
- related: Affiliated but not hierarchical (e.g., university hospital)
- predecessor: Historical entity that ceased operations
- successor: Current entity after merger/rename

Note: ~17K parent-child relationships exist; ~1.8% of orgs have multiple parents.
"""


def fetch_ror_record(ror_id: str) -> Optional[Dict]:
    """
    Fetch a ROR record by ID.

    ROR IDs are URLs like https://ror.org/0130frc33 (Stanford University)
    The API accepts just the ID portion: 0130frc33

    Example:
        >>> record = fetch_ror_record("0130frc33")  # Stanford
        >>> print(record['name'])
        'Stanford University'
        >>> for rel in record.get('relationships', []):
        ...     print(f"{rel['type']}: {rel['label']}")
    """
    # Strip URL prefix if present
    if ror_id.startswith("https://ror.org/"):
        ror_id = ror_id.replace("https://ror.org/", "")

    url = f"https://api.ror.org/organizations/{ror_id}"

    try:
        response = requests.get(url, timeout=30)
        response.raise_for_status()
        return response.json()
    except requests.RequestException as e:
        print(f"Error fetching ROR {ror_id}: {e}")
        return None


def search_ror_affiliation(affiliation_string: str) -> List[Dict]:
    """
    Use ROR's affiliation matching API to match organization names.

    This is particularly useful for matching clinical trial sponsor names
    to ROR records.

    Example:
        >>> results = search_ror_affiliation("Stanford School of Medicine")
        >>> for r in results:
        ...     print(f"{r['organization']['name']}: {r['score']}")
    """
    url = "https://api.ror.org/organizations"
    params = {"affiliation": affiliation_string}

    try:
        response = requests.get(url, params=params, timeout=30)
        response.raise_for_status()
        return response.json().get('items', [])
    except requests.RequestException as e:
        print(f"Error searching ROR: {e}")
        return []


def get_ror_hierarchy(ror_id: str, direction: str = "both") -> Dict:
    """
    Build organization hierarchy from ROR relationships.

    Args:
        ror_id: ROR identifier
        direction: "up" (parents), "down" (children), or "both"

    Returns:
        Dict with 'parents', 'children', and 'related' organizations
    """
    record = fetch_ror_record(ror_id)
    if not record:
        return {}

    hierarchy = {
        "organization": {
            "id": record.get("id"),
            "name": record.get("name"),
            "types": record.get("types", [])
        },
        "parents": [],
        "children": [],
        "related": []
    }

    for rel in record.get("relationships", []):
        rel_type = rel.get("type")
        rel_info = {
            "id": rel.get("id"),
            "label": rel.get("label"),
            "type": rel_type
        }

        if rel_type == "Parent":
            hierarchy["parents"].append(rel_info)
        elif rel_type == "Child":
            hierarchy["children"].append(rel_info)
        elif rel_type == "Related":
            hierarchy["related"].append(rel_info)

    return hierarchy


# =============================================================================
# SECTION 4: WIKIDATA
# =============================================================================
"""
Wikidata - Structured knowledge base with organizational relationships
- Crowdsourced, real-time updates
- Good coverage for major organizations
- Free SPARQL endpoint

Key Properties:
- P749: parent organization
- P355: subsidiary (child organization)
- P127: owned by (can include ownership percentage via P1107 qualifier)
- P1830: owner of
- P17: country
- P31: instance of (organization type)

Note: P355 inverse constraint is deprecated; prefer P749 for hierarchies.
"""

WIKIDATA_SPARQL_ENDPOINT = "https://query.wikidata.org/sparql"


def query_wikidata_sparql(query: str) -> List[Dict]:
    """
    Execute a SPARQL query against Wikidata.

    Example:
        >>> query = '''
        ... SELECT ?item ?itemLabel WHERE {
        ...   ?item wdt:P31 wd:Q43229 .  # instance of: organization
        ...   ?item wdt:P17 wd:Q30 .      # country: USA
        ...   SERVICE wikibase:label { bd:serviceParam wikibase:language "en". }
        ... } LIMIT 10
        ... '''
        >>> results = query_wikidata_sparql(query)
    """
    headers = {
        "Accept": "application/sparql-results+json",
        "User-Agent": "OrgEntityLinker/1.0 (research project)"
    }

    try:
        response = requests.get(
            WIKIDATA_SPARQL_ENDPOINT,
            params={"query": query},
            headers=headers,
            timeout=60
        )
        response.raise_for_status()
        results = response.json()
        return results.get("results", {}).get("bindings", [])
    except requests.RequestException as e:
        print(f"SPARQL query error: {e}")
        return []


def get_wikidata_org_hierarchy(wikidata_id: str) -> Dict:
    """
    Get organization hierarchy from Wikidata.

    Args:
        wikidata_id: Wikidata entity ID (e.g., "Q212322" for Pfizer)

    Returns:
        Dict with parent organizations, subsidiaries, and owned entities

    Example:
        >>> hierarchy = get_wikidata_org_hierarchy("Q212322")  # Pfizer
        >>> print(f"Subsidiaries: {len(hierarchy['subsidiaries'])}")
    """
    query = f"""
    SELECT ?parent ?parentLabel ?subsidiary ?subsidiaryLabel ?ownedBy ?ownedByLabel WHERE {{
      # Parent organization
      OPTIONAL {{
        wd:{wikidata_id} wdt:P749 ?parent .
      }}

      # Subsidiaries (child organizations)
      OPTIONAL {{
        wd:{wikidata_id} wdt:P355 ?subsidiary .
      }}

      # Owned by (may include ownership percentage)
      OPTIONAL {{
        wd:{wikidata_id} wdt:P127 ?ownedBy .
      }}

      SERVICE wikibase:label {{ bd:serviceParam wikibase:language "en". }}
    }}
    """

    results = query_wikidata_sparql(query)

    hierarchy = {
        "wikidata_id": wikidata_id,
        "parents": [],
        "subsidiaries": [],
        "owned_by": []
    }

    seen = {"parents": set(), "subsidiaries": set(), "owned_by": set()}

    for row in results:
        if "parent" in row:
            parent_id = row["parent"]["value"].split("/")[-1]
            if parent_id not in seen["parents"]:
                seen["parents"].add(parent_id)
                hierarchy["parents"].append({
                    "id": parent_id,
                    "label": row.get("parentLabel", {}).get("value", "")
                })

        if "subsidiary" in row:
            sub_id = row["subsidiary"]["value"].split("/")[-1]
            if sub_id not in seen["subsidiaries"]:
                seen["subsidiaries"].add(sub_id)
                hierarchy["subsidiaries"].append({
                    "id": sub_id,
                    "label": row.get("subsidiaryLabel", {}).get("value", "")
                })

        if "ownedBy" in row:
            owner_id = row["ownedBy"]["value"].split("/")[-1]
            if owner_id not in seen["owned_by"]:
                seen["owned_by"].add(owner_id)
                hierarchy["owned_by"].append({
                    "id": owner_id,
                    "label": row.get("ownedByLabel", {}).get("value", "")
                })

    return hierarchy


def find_wikidata_org_by_identifier(identifier_type: str, identifier_value: str) -> Optional[str]:
    """
    Find Wikidata entity by external identifier.

    Supported identifier types:
    - "ROR": P6782 (ROR ID)
    - "GRID": P2427 (GRID ID)
    - "LEI": P1278 (Legal Entity Identifier)
    - "OpenCorporates": P1320 (OpenCorporates ID)

    Example:
        >>> qid = find_wikidata_org_by_identifier("ROR", "0130frc33")
        >>> print(qid)  # Q41506 (Stanford University)
    """
    property_map = {
        "ROR": "P6782",
        "GRID": "P2427",
        "LEI": "P1278",
        "OpenCorporates": "P1320",
        "ISNI": "P213"
    }

    prop = property_map.get(identifier_type)
    if not prop:
        print(f"Unknown identifier type: {identifier_type}")
        return None

    query = f"""
    SELECT ?item WHERE {{
      ?item wdt:{prop} "{identifier_value}" .
    }} LIMIT 1
    """

    results = query_wikidata_sparql(query)

    if results:
        return results[0]["item"]["value"].split("/")[-1]
    return None


# Advanced query: Find all pharma companies with subsidiaries
PHARMA_SUBSIDIARIES_QUERY = """
SELECT ?company ?companyLabel ?subsidiary ?subsidiaryLabel WHERE {
  ?company wdt:P31 wd:Q507619 .  # instance of: pharmaceutical company
  ?company wdt:P355 ?subsidiary .

  SERVICE wikibase:label { bd:serviceParam wikibase:language "en". }
}
ORDER BY ?companyLabel
LIMIT 500
"""


# =============================================================================
# SECTION 5: CROSSREF FUNDER REGISTRY
# =============================================================================
"""
Crossref Open Funder Registry
- 30K+ funders with explicit hierarchies
- Research-focused organizations
- Transitioning to ROR (ROR ID is now preferred)

Available formats:
- RDF file (with relationships): GitLab repository
- CSV: Names and identifiers only
- JSON: Via API
- API: http://api.crossref.org/funders

Hierarchy is returned in 'hierarchy-names' field showing parent-child structure.
"""

CROSSREF_FUNDERS_API = "https://api.crossref.org/funders"


def search_crossref_funders(query: str, limit: int = 20) -> List[Dict]:
    """
    Search Crossref Funder Registry by name.

    Example:
        >>> results = search_crossref_funders("National Science Foundation")
        >>> for r in results:
        ...     print(f"{r['id']}: {r['name']}")
    """
    url = CROSSREF_FUNDERS_API
    params = {"query": query, "rows": limit}

    try:
        response = requests.get(url, params=params, timeout=30)
        response.raise_for_status()
        return response.json().get("message", {}).get("items", [])
    except requests.RequestException as e:
        print(f"Error searching Crossref funders: {e}")
        return []


def get_crossref_funder(funder_id: str) -> Optional[Dict]:
    """
    Get detailed funder information including hierarchy.

    The response includes 'hierarchy-names' showing organizational structure.

    Example:
        >>> funder = get_crossref_funder("100000001")  # NSF
        >>> print(funder['name'])
        >>> print(funder.get('hierarchy-names', {}))
    """
    url = f"{CROSSREF_FUNDERS_API}/{funder_id}"

    try:
        response = requests.get(url, timeout=30)
        response.raise_for_status()
        return response.json().get("message", {})
    except requests.RequestException as e:
        print(f"Error fetching funder {funder_id}: {e}")
        return None


# Funder Registry bulk download
FUNDER_REGISTRY_DOWNLOADS = {
    "rdf": "https://gitlab.com/crossref/open_funder_registry/-/raw/master/registry.rdf",
    "csv": "https://gitlab.com/crossref/open_funder_registry/-/raw/master/funders.csv",
    "json": "https://gitlab.com/crossref/open_funder_registry/-/raw/master/funders.json"
}


# =============================================================================
# SECTION 6: OPENCORPORATES
# =============================================================================
"""
OpenCorporates
- 200M+ companies globally
- Best coverage: US, UK, EU jurisdictions
- Contains: officers, jurisdictions, basic ownership

Access:
- Free API: Rate limited, requires API key
- Bulk data: Commercial license required
- Scraping: Prohibited

License: Open Database License (ODbL) for data, commercial for API access
"""


def search_opencorporates(query: str, jurisdiction: str = None) -> List[Dict]:
    """
    Search OpenCorporates for companies (requires API key for production use).

    Note: This uses the public endpoint which is heavily rate-limited.
    For production, obtain an API key from OpenCorporates.

    Args:
        query: Company name to search
        jurisdiction: Optional jurisdiction code (e.g., "us_de" for Delaware)

    Example:
        >>> results = search_opencorporates("Pfizer", jurisdiction="us_de")
    """
    url = "https://api.opencorporates.com/v0.4/companies/search"
    params = {"q": query}
    if jurisdiction:
        params["jurisdiction_code"] = jurisdiction

    try:
        response = requests.get(url, params=params, timeout=30)
        response.raise_for_status()
        return response.json().get("results", {}).get("companies", [])
    except requests.RequestException as e:
        print(f"Error searching OpenCorporates: {e}")
        return []


# =============================================================================
# SECTION 7: SEC EDGAR (US Public Companies)
# =============================================================================
"""
SEC EDGAR - US Securities filings
- Exhibit 21: Complete subsidiary lists with ownership percentages
- Form SC 13D/G: Beneficial ownership disclosures
- ~7,000 new subsidiary lists filed annually
- Data back to 2003

Access Options:
1. Official SEC APIs (free, no auth): data.sec.gov
2. sec-api.io (commercial): Parsed Exhibit 21 data in JSON
3. CorpWatch API (free but unmaintained since 2010)

Challenge: Exhibit 21 is not standardized format, requires parsing/ML
"""

SEC_COMPANY_SEARCH = "https://efts.sec.gov/LATEST/search-index"
SEC_SUBMISSIONS_API = "https://data.sec.gov/submissions/CIK{cik}.json"


def get_sec_company_filings(cik: str) -> Optional[Dict]:
    """
    Get SEC filing history for a company by CIK.

    Args:
        cik: Central Index Key (10-digit, zero-padded)

    Example:
        >>> filings = get_sec_company_filings("0000078003")  # Pfizer
        >>> recent_10k = [f for f in filings['filings']['recent']['form'] if f == '10-K']
    """
    # Ensure CIK is 10 digits with leading zeros
    cik = str(cik).zfill(10)
    url = f"https://data.sec.gov/submissions/CIK{cik}.json"

    headers = {
        "User-Agent": "OrgEntityLinker research@example.com",
        "Accept": "application/json"
    }

    try:
        response = requests.get(url, headers=headers, timeout=30)
        response.raise_for_status()
        return response.json()
    except requests.RequestException as e:
        print(f"Error fetching SEC data for CIK {cik}: {e}")
        return None


# =============================================================================
# SECTION 8: CLINICAL TRIALS GOV
# =============================================================================
"""
ClinicalTrials.gov API (v2)
- Sponsor and collaborator organization information
- No native ROR identifiers (external matching required)
- Common challenge: "Pfizer" vs "Pfizer Inc" vs "Pfizer Global R&D"

API: https://clinicaltrials.gov/data-api/api
"""

CTGOV_API = "https://clinicaltrials.gov/api/v2/studies"


def search_clinical_trials_by_sponsor(sponsor_name: str, limit: int = 100) -> List[Dict]:
    """
    Search ClinicalTrials.gov for studies by sponsor name.

    Example:
        >>> trials = search_clinical_trials_by_sponsor("Pfizer", limit=10)
        >>> for t in trials:
        ...     print(t['protocolSection']['identificationModule']['nctId'])
    """
    params = {
        "query.spons": sponsor_name,
        "pageSize": limit,
        "format": "json"
    }

    try:
        response = requests.get(CTGOV_API, params=params, timeout=60)
        response.raise_for_status()
        return response.json().get("studies", [])
    except requests.RequestException as e:
        print(f"Error searching ClinicalTrials.gov: {e}")
        return []


def extract_sponsors_from_trial(study: Dict) -> List[Dict]:
    """
    Extract sponsor and collaborator organizations from a CT.gov study record.

    Returns list of organizations with their roles (lead_sponsor, collaborator).
    """
    sponsors = []

    protocol = study.get("protocolSection", {})
    sponsor_module = protocol.get("sponsorCollaboratorsModule", {})

    # Lead sponsor
    lead = sponsor_module.get("leadSponsor", {})
    if lead:
        sponsors.append({
            "name": lead.get("name"),
            "class": lead.get("class"),  # INDUSTRY, FED, NIH, OTHER
            "role": "lead_sponsor"
        })

    # Collaborators
    for collab in sponsor_module.get("collaborators", []):
        sponsors.append({
            "name": collab.get("name"),
            "class": collab.get("class"),
            "role": "collaborator"
        })

    return sponsors


# =============================================================================
# SECTION 9: UNIFIED GRAPH SCHEMA
# =============================================================================
"""
Proposed Graph Schema for Organization Relationships

Nodes (Organizations):
- id: internal unique identifier
- name: canonical name
- aliases: list of alternate names
- identifiers: {ror, grid, lei, wikidata, opencorporates, crossref_funder}
- type: company | university | hospital | ngo | government | research_institute
- country: ISO country code
- status: active | inactive | merged
- source_confidence: dict of source -> confidence score

Edges (Relationships):
- source_org_id
- target_org_id
- relationship_type: parent | child | related | predecessor | successor | funder
- ownership_percentage: float (0-100, null if unknown)
- effective_date: date relationship became active
- end_date: date relationship ended (null if current)
- source: data source that provided this relationship
- confidence: confidence score (0-1)
"""

from dataclasses import dataclass, field
from datetime import date
from typing import Set


@dataclass
class OrganizationNode:
    """Graph node representing an organization."""
    id: str
    name: str
    aliases: Set[str] = field(default_factory=set)

    # External identifiers
    ror_id: Optional[str] = None
    grid_id: Optional[str] = None
    lei: Optional[str] = None
    wikidata_id: Optional[str] = None
    opencorporates_url: Optional[str] = None
    crossref_funder_id: Optional[str] = None
    sec_cik: Optional[str] = None

    # Metadata
    org_type: Optional[str] = None
    country: Optional[str] = None
    status: str = "active"

    # Provenance tracking
    source_confidence: Dict[str, float] = field(default_factory=dict)


@dataclass
class RelationshipEdge:
    """Graph edge representing an organizational relationship."""
    source_org_id: str
    target_org_id: str
    relationship_type: RelationshipType

    ownership_percentage: Optional[float] = None
    effective_date: Optional[date] = None
    end_date: Optional[date] = None

    # Provenance
    data_source: str = ""
    confidence: float = 1.0

    def is_active(self) -> bool:
        """Check if relationship is currently active."""
        if self.end_date is None:
            return True
        return date.today() < self.end_date


class OrganizationGraph:
    """
    Graph structure for organization relationships.

    Supports:
    - Multiple identifiers per organization
    - Multiple relationship types
    - Temporal relationships (with effective/end dates)
    - Provenance tracking (which source provided data)
    - Conflict resolution (when sources disagree)
    """

    def __init__(self):
        self.nodes: Dict[str, OrganizationNode] = {}
        self.edges: List[RelationshipEdge] = []

        # Indexes for efficient lookup
        self._ror_index: Dict[str, str] = {}
        self._lei_index: Dict[str, str] = {}
        self._wikidata_index: Dict[str, str] = {}
        self._name_index: Dict[str, Set[str]] = {}

    def add_organization(self, org: OrganizationNode) -> str:
        """Add organization to graph, updating indexes."""
        self.nodes[org.id] = org

        # Update indexes
        if org.ror_id:
            self._ror_index[org.ror_id] = org.id
        if org.lei:
            self._lei_index[org.lei] = org.id
        if org.wikidata_id:
            self._wikidata_index[org.wikidata_id] = org.id

        # Name index (normalized)
        name_key = org.name.lower().strip()
        if name_key not in self._name_index:
            self._name_index[name_key] = set()
        self._name_index[name_key].add(org.id)

        return org.id

    def add_relationship(self, edge: RelationshipEdge):
        """Add relationship edge to graph."""
        self.edges.append(edge)

    def find_by_identifier(self, identifier_type: str, value: str) -> Optional[OrganizationNode]:
        """Find organization by external identifier."""
        index_map = {
            "ror": self._ror_index,
            "lei": self._lei_index,
            "wikidata": self._wikidata_index
        }

        index = index_map.get(identifier_type.lower())
        if index and value in index:
            return self.nodes.get(index[value])
        return None

    def get_parents(self, org_id: str, active_only: bool = True) -> List[OrganizationNode]:
        """Get parent organizations."""
        parents = []
        for edge in self.edges:
            if edge.source_org_id == org_id and edge.relationship_type == RelationshipType.PARENT:
                if not active_only or edge.is_active():
                    parent = self.nodes.get(edge.target_org_id)
                    if parent:
                        parents.append(parent)
        return parents

    def get_children(self, org_id: str, active_only: bool = True) -> List[OrganizationNode]:
        """Get child/subsidiary organizations."""
        children = []
        for edge in self.edges:
            if edge.target_org_id == org_id and edge.relationship_type == RelationshipType.PARENT:
                if not active_only or edge.is_active():
                    child = self.nodes.get(edge.source_org_id)
                    if child:
                        children.append(child)
        return children

    def get_ultimate_parent(self, org_id: str) -> Optional[OrganizationNode]:
        """Traverse up hierarchy to find ultimate parent."""
        current = org_id
        visited = set()

        while current not in visited:
            visited.add(current)
            parents = self.get_parents(current)
            if not parents:
                return self.nodes.get(current)
            current = parents[0].id  # Follow first parent

        return self.nodes.get(current)


# =============================================================================
# SECTION 10: COVERAGE ANALYSIS APPROACH
# =============================================================================
"""
Coverage Analysis Strategy

Goal: Understand overlap and complementarity of data sources

Steps:
1. Sample organizations from your existing ROR/GRID baseline
2. For each organization, attempt to find matches in:
   - LEI/GLEIF (by name search)
   - Wikidata (by ROR ID lookup via P6782)
   - OpenCorporates (by name search)
   - Crossref (by name search)
3. Calculate coverage percentages by organization type

Expected patterns:
- Universities: High ROR, medium Wikidata, low LEI
- Pharma companies: High LEI, medium Wikidata, medium OpenCorporates
- Research hospitals: Medium ROR, medium Wikidata, variable LEI
- Government agencies: High Wikidata, low LEI, high Crossref
"""


def analyze_coverage(sample_orgs: List[Dict], verbose: bool = True) -> Dict:
    """
    Analyze coverage of sample organizations across data sources.

    Args:
        sample_orgs: List of dicts with 'name', 'ror_id' (optional), 'type'

    Returns:
        Coverage statistics by data source and organization type
    """
    results = {
        "total": len(sample_orgs),
        "by_source": {
            "lei": {"found": 0, "not_found": 0},
            "wikidata": {"found": 0, "not_found": 0},
            "opencorporates": {"found": 0, "not_found": 0},
            "crossref": {"found": 0, "not_found": 0}
        },
        "by_type": {},
        "matches": []
    }

    for i, org in enumerate(sample_orgs):
        if verbose:
            print(f"Processing {i+1}/{len(sample_orgs)}: {org['name']}")

        org_type = org.get("type", "unknown")
        if org_type not in results["by_type"]:
            results["by_type"][org_type] = {
                "total": 0, "lei": 0, "wikidata": 0,
                "opencorporates": 0, "crossref": 0
            }
        results["by_type"][org_type]["total"] += 1

        match_info = {"name": org["name"], "type": org_type, "matches": {}}

        # Try LEI
        lei_results = search_lei_by_name(org["name"])
        if lei_results:
            results["by_source"]["lei"]["found"] += 1
            results["by_type"][org_type]["lei"] += 1
            match_info["matches"]["lei"] = lei_results[0].get("attributes", {}).get("lei")
        else:
            results["by_source"]["lei"]["not_found"] += 1

        # Try Wikidata (via ROR if available)
        wikidata_match = None
        if org.get("ror_id"):
            wikidata_match = find_wikidata_org_by_identifier("ROR", org["ror_id"])

        if wikidata_match:
            results["by_source"]["wikidata"]["found"] += 1
            results["by_type"][org_type]["wikidata"] += 1
            match_info["matches"]["wikidata"] = wikidata_match
        else:
            results["by_source"]["wikidata"]["not_found"] += 1

        # Try Crossref
        crossref_results = search_crossref_funders(org["name"], limit=1)
        if crossref_results:
            results["by_source"]["crossref"]["found"] += 1
            results["by_type"][org_type]["crossref"] += 1
            match_info["matches"]["crossref"] = crossref_results[0].get("id")
        else:
            results["by_source"]["crossref"]["not_found"] += 1

        results["matches"].append(match_info)

        # Rate limiting
        time.sleep(0.5)

    return results


# =============================================================================
# SECTION 11: EXAMPLE USE CASE IMPLEMENTATIONS
# =============================================================================

def build_pharma_hierarchy_example():
    """
    Example: Build organization hierarchy for a pharma company.

    Uses multiple sources to construct complete ownership tree.
    """
    print("=" * 60)
    print("Example: Building Pfizer Hierarchy")
    print("=" * 60)

    # Step 1: Start with known identifier
    pfizer_wikidata = "Q212322"

    # Step 2: Get Wikidata relationships
    print("\n1. Fetching Wikidata hierarchy...")
    wd_hierarchy = get_wikidata_org_hierarchy(pfizer_wikidata)
    print(f"   Found {len(wd_hierarchy.get('subsidiaries', []))} subsidiaries in Wikidata")

    # Step 3: Search LEI for corporate structure
    print("\n2. Searching LEI database...")
    lei_results = search_lei_by_name("Pfizer")
    print(f"   Found {len(lei_results)} LEI records matching 'Pfizer'")

    if lei_results:
        # Get relationships for main Pfizer entity
        main_lei = lei_results[0].get("attributes", {}).get("lei")
        if main_lei:
            print(f"   Main LEI: {main_lei}")
            lei_rels = fetch_lei_relationships(main_lei)
            if lei_rels.get("ultimate_parent"):
                print(f"   Ultimate parent found in GLEIF")

    # Step 4: Check ROR for research affiliations
    print("\n3. Searching ROR...")
    ror_results = search_ror_affiliation("Pfizer")
    if ror_results:
        print(f"   Found {len(ror_results)} ROR matches")
        for r in ror_results[:3]:
            org = r.get("organization", {})
            print(f"   - {org.get('name')} ({org.get('id')})")

    return {
        "wikidata": wd_hierarchy,
        "lei_count": len(lei_results),
        "ror_count": len(ror_results) if ror_results else 0
    }


def build_university_system_example():
    """
    Example: Build hierarchy for a university system.

    Universities have complex structures with affiliated hospitals,
    research institutes, and schools that are legally distinct.
    """
    print("=" * 60)
    print("Example: Building Stanford University System")
    print("=" * 60)

    # Stanford's ROR ID
    stanford_ror = "0130frc33"

    print("\n1. Fetching ROR hierarchy...")
    hierarchy = get_ror_hierarchy(stanford_ror)

    print(f"   Organization: {hierarchy.get('organization', {}).get('name')}")
    print(f"   Children: {len(hierarchy.get('children', []))}")
    print(f"   Related: {len(hierarchy.get('related', []))}")

    for child in hierarchy.get("children", [])[:5]:
        print(f"   - {child['label']} (child)")

    for related in hierarchy.get("related", [])[:5]:
        print(f"   - {related['label']} (related)")

    return hierarchy


def clinical_trial_sponsor_matching_example():
    """
    Example: Match clinical trial sponsors to organization identifiers.

    This is a key use case for improving entity linking in clinical data.
    """
    print("=" * 60)
    print("Example: Clinical Trial Sponsor Matching")
    print("=" * 60)

    # Search for trials by a sponsor
    print("\n1. Fetching clinical trials sponsored by Pfizer...")
    trials = search_clinical_trials_by_sponsor("Pfizer", limit=5)

    # Extract unique sponsor names
    all_sponsors = []
    for trial in trials:
        sponsors = extract_sponsors_from_trial(trial)
        all_sponsors.extend(sponsors)

    unique_names = set(s["name"] for s in all_sponsors if s.get("name"))
    print(f"\n2. Found {len(unique_names)} unique sponsor name variations:")
    for name in list(unique_names)[:10]:
        print(f"   - {name}")

    # Try to match to ROR
    print("\n3. Attempting ROR matching...")
    for name in list(unique_names)[:3]:
        matches = search_ror_affiliation(name)
        if matches:
            best = matches[0]
            org = best.get("organization", {})
            print(f"   '{name}' -> {org.get('name')} (score: {best.get('score', 'N/A')})")
        else:
            print(f"   '{name}' -> No match")

    return unique_names


# =============================================================================
# SECTION 12: RECOMMENDATIONS
# =============================================================================
"""
RECOMMENDATIONS FOR INTEGRATION

Priority 1: LEI/GLEIF Integration
- Download Level 2 relationship data (free, ~600K relationships)
- Best for: pharmaceutical companies, financial institutions, large corporations
- Provides: legal ownership structure with parent-subsidiary relationships
- Trade-off: Limited to entities with LEI (primarily larger companies)

Priority 2: Wikidata Cross-Referencing
- Use existing ROR IDs to find Wikidata entities (via P6782)
- Query P749 (parent) and P355 (subsidiary) relationships
- Best for: major organizations, research institutions, government bodies
- Trade-off: Crowdsourced quality, may have gaps

Priority 3: Crossref Funder Registry (for research context)
- Download RDF file for complete hierarchy data
- Best for: funding organizations, government agencies, foundations
- Note: Transitioning to ROR, so prioritize ROR IDs where available

Priority 4: OpenCorporates (supplementary)
- Use for validation and gap-filling only (due to API restrictions)
- Best for: US/UK/EU corporations not in other sources
- Trade-off: Rate limits on free tier, commercial license for bulk

KEY TRADE-OFFS:

1. Breadth vs Depth
   - More sources = better coverage but potential conflicts
   - Recommendation: Start with LEI + ROR + Wikidata core

2. Academic vs Corporate
   - ROR excels for universities/research institutes
   - LEI excels for corporations
   - Wikidata bridges both but with varying quality

3. Ownership vs Affiliation
   - LEI: Legal ownership (consolidation relationships)
   - ROR: Mix of ownership and affiliation (parent/child vs related)
   - Wikidata: Best for distinguishing via P127 (owned by) vs P749 (parent org)

4. Maintenance Burden
   - LEI: Quarterly bulk updates, well-structured
   - Wikidata: Real-time but requires monitoring for quality
   - ROR: Regular releases, high quality, academic focus
   - Crossref: Moving to ROR, monitor deprecation

INTEGRATION STRATEGY:

Phase 1: Build identifier mapping
- For each org in your baseline, find: LEI, Wikidata ID, Crossref ID
- Create unified identifier index

Phase 2: Import relationship data
- Download LEI Level 2 data for corporate relationships
- Query Wikidata for parent/subsidiary edges
- Import ROR relationships (already in your baseline)

Phase 3: Relationship reconciliation
- Merge relationships from multiple sources
- Handle conflicts (e.g., LEI says 100%, SEC says 95%)
- Add temporal tracking for M&A events

Phase 4: Extend entity coverage
- Add new organizations from LEI not in ROR
- Add funding organizations from Crossref
- Consider OpenCorporates for specific gaps
"""


# =============================================================================
# MAIN: Run Examples
# =============================================================================

if __name__ == "__main__":
    print("\n" + "=" * 70)
    print("ORGANIZATION ENTITY LINKING EXPANSION - RESEARCH NOTEBOOK")
    print("=" * 70)

    print("\n[Note: Running examples requires network access to APIs]")
    print("[Some examples may fail due to rate limits or API availability]\n")

    # Uncomment to run examples:

    # Example 1: Pharma company hierarchy
    # build_pharma_hierarchy_example()

    # Example 2: University system
    # build_university_system_example()

    # Example 3: Clinical trial sponsor matching
    # clinical_trial_sponsor_matching_example()

    # Example 4: Coverage analysis (requires sample data)
    # sample = [
    #     {"name": "Stanford University", "ror_id": "0130frc33", "type": "university"},
    #     {"name": "Pfizer Inc", "type": "company"},
    #     {"name": "National Institutes of Health", "type": "government"},
    # ]
    # results = analyze_coverage(sample)
    # print(json.dumps(results, indent=2))

    print("\nResearch notebook created successfully!")
    print("See code sections for:")
    print("  - Data source access patterns and API examples")
    print("  - Unified graph schema for organization relationships")
    print("  - Coverage analysis methodology")
    print("  - Integration recommendations")
