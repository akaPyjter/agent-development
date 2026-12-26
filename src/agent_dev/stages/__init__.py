"""The stages in process order. Each has its own folder: contract, gate, prompt, document."""

from agent_dev.stages.analysis.stage import AnalysisStage
from agent_dev.stages.base import Stage
from agent_dev.stages.delivery.stage import DeliveryStage
from agent_dev.stages.development.stage import DevelopmentStage
from agent_dev.stages.qa.stage import QaStage
from agent_dev.stages.story.stage import StoryStage
from agent_dev.stages.tech_design.stage import TechDesignStage

STAGES: dict[str, Stage] = {
    stage.key: stage
    for stage in (
        AnalysisStage(),
        StoryStage(),
        TechDesignStage(),
        DevelopmentStage(),
        QaStage(),
        DeliveryStage(),
    )
}
