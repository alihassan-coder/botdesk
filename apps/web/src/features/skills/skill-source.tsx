import { Badge } from "@/components/ui/badge";
import type { Skill } from "@/data/types";

/** Where a skill came from: written here, or imported from skills.sh (with its "owner/repo"). */
export function SkillSource({ skill }: { skill: Pick<Skill, "source" | "sourceRef"> }) {
  if (skill.source === "skills.sh") {
    const repo = skill.sourceRef?.split("/").slice(0, 2).join("/");
    return (
      <Badge variant="secondary" className="font-normal" title={skill.sourceRef}>
        skills.sh{repo ? ` · ${repo}` : ""}
      </Badge>
    );
  }
  return (
    <Badge variant="outline" className="font-normal">
      Written here
    </Badge>
  );
}
