from backend.app.matching import GENERIC_KEYS, canonical, key_set, keyed_terms
from backend.app.services import check_claim, terms


def test_inflections_share_a_key():
    assert canonical("pipelines") == canonical("pipeline")
    assert canonical("reporting") == canonical("reports")
    assert canonical("queries") == canonical("query")
    assert canonical("APIs") == canonical("api")
    assert canonical("built") == canonical("building")
    assert canonical("led") == canonical("leading")


def test_names_ending_like_plurals_are_not_stemmed():
    assert canonical("kubernetes") == "kubernetes"
    assert canonical("pandas") == "pandas"
    assert canonical("analysis") != canonical("analyst")


def test_aliases_and_phrases_share_a_key():
    assert canonical("k8s") == canonical("Kubernetes")
    assert canonical("postgres") == canonical("PostgreSQL")
    text = "Built machine learning models"
    assert canonical("ML") in keyed_terms(text, terms(text))


def test_phrase_words_are_not_matched_separately():
    text = "machine learning platform"
    keys = keyed_terms(text, terms(text))
    assert "machine-learning" in keys
    assert canonical("learning") not in keys


def test_job_terms_use_synonyms_and_keep_their_wording():
    text = "Run k8s clusters and ML pipelines in Python."
    source = "Built machine learning pipeline on Kubernetes with Python"
    shared = {word for key, word in keyed_terms(text, terms(text)).items()
              if key in key_set(source, terms(source))}
    assert {"k8s", "ml", "pipelines", "python"} <= shared
    assert "clusters" not in shared


def test_claim_check_accepts_reworded_terms():
    evidence = {1: {"id": 1, "company": "", "project": "", "role": "", "content":
                    "Built ML pipelines on k8s.", "skills": [], "start_date": "", "end_date": ""}}
    job = "Design machine learning pipeline on Kubernetes."
    result = check_claim("Designed a machine learning pipeline on Kubernetes", [1], job,
                         "Designed data systems.", evidence)
    assert result["unsupported_job_terms"] == []


def test_claim_check_still_flags_missing_skill():
    job = "Experience with Tableau reporting."
    result = check_claim("Created Tableau reports", [], job, "Created Power BI dashboards.", {})
    assert result["unsupported_job_terms"] == ["reports", "tableau"]


def test_derived_nouns_and_same_meaning_verbs_share_a_key():
    assert canonical("automation") == canonical("automate") == canonical("automated")
    assert canonical("management") == canonical("managed")
    assert canonical("ran") == canonical("operated")
    assert canonical("developed") == canonical("built")
    assert canonical("leveraging") == canonical("used")


def test_scope_verbs_are_not_grouped():
    assert canonical("owned") != canonical("maintained")
    assert canonical("led") != canonical("participated")
    assert canonical("managed") != canonical("supported")


def test_es_is_stripped_only_after_sibilants():
    assert canonical("times") == canonical("time")
    assert canonical("classes") == canonical("class")
    assert canonical("matches") == canonical("match")
    assert canonical("caches") == canonical("cache")
    assert canonical("times") in GENERIC_KEYS  # ignored by the mixed-source check


def test_ci_cd_pipelines_is_not_an_unsupported_job_term():
    job = "Own continuous integration pipelines and Terraform."
    resume = "Maintained CI/CD with GitHub Actions for 15 repositories."
    ok = check_claim("Maintained CI/CD pipelines with GitHub Actions for 15 repositories.",
                     [], job, resume, {})
    assert ok["unsupported_job_terms"] == []
    flagged = check_claim("Maintained Terraform pipelines for 15 repositories.", [], job, resume, {})
    assert flagged["unsupported_job_terms"] == ["pipelines", "terraform"]


def test_continuous_integration_pipelines_reads_as_ci_cd():
    job = "Own continuous integration pipelines."
    result = check_claim("Maintained continuous integration pipelines for 15 repositories.",
                         [], job, "Maintained CI/CD for 15 repositories.", {})
    assert result["unsupported_job_terms"] == []
