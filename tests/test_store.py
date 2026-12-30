from concurrent.futures import ThreadPoolExecutor

from agent_dev.core.models import Review
from agent_dev.core.store import Store


def test_runs_that_start_at_the_same_moment_are_all_remembered(tmp_path):
    store = Store(tmp_path)
    repos = [tmp_path / f"repo-{number}" for number in range(8)]
    with ThreadPoolExecutor(8) as pool:
        list(pool.map(store.remember_repo, [*repos, *repos]))
    assert sorted(store.repos()) == sorted(repos)


def test_only_the_turn_that_starts_again_is_forgotten(tmp_path):
    store = Store(tmp_path)
    store.run_dir(1).mkdir(parents=True)
    for name in ("story", "review-story", "challenge-story", "tech_design"):
        for number in (1, 2):
            store.save_output(1, name, number, Review())
    store.drop_outputs(1, "story", 2)
    kept = {path.stem for path in (store.run_dir(1) / "outputs").iterdir()}
    assert kept == {
        *("story-1", "review-story-1", "challenge-story-1"),
        *("tech_design-1", "tech_design-2"),
    }
