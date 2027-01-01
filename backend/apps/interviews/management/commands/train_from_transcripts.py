"""Learn from stored interviews: per question how often it was asked, its average score and whether people had to
ask for it again. Refreshes the counts on banked questions and prints the rest as JSON. The interviewer itself reads
the same figures live (services.question_stats), so nothing has to be run for it to use them."""
import json

from django.core.management.base import BaseCommand
from django.db.models import Avg, Count

from apps.interviews.models import InterviewMessage, InterviewQuestion
from apps.interviews.services import question_stats


class Command(BaseCommand):
    help = "Aggregate interview transcripts per question."

    def handle(self, *args, **options):
        banked = (InterviewMessage.objects.filter(question__isnull=False, score__isnull=False)
                  .values("question_id").annotate(asked=Count("id"), average=Avg("score")))
        for row in banked:
            InterviewQuestion.objects.filter(pk=row["question_id"]).update(
                times_asked=row["asked"], avg_score=round(row["average"], 1))
        stats = question_stats.aggregate()
        confusing = sorted(k for k, r in stats.items() if r["asked_again"] and r["asked_again"] * 2 >= max(1, r["asked"]))
        self.stdout.write(json.dumps({"banked_questions_updated": len(banked), "confusing": confusing, "questions": stats},
                                     ensure_ascii=False, indent=1))
