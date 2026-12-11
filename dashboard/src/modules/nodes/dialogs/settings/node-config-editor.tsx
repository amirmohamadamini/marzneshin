import { lazy, Suspense } from "react";
import { useNodesSettings } from "./use-nodes-settings";
import { Button, Awaiting } from "@marzneshin/common/components";
import { useTranslation } from "react-i18next";
import type { NodeType } from "../..";

const Editor = lazy(() => import("./monaco-editor"));

export const NodeConfigEditor = ({
  entity,
  backend,
}: { entity: NodeType; backend: string }) => {
  const { t } = useTranslation();
  const {
    payloadValidity,
    language,
    config,
    isFetching,
    handleConfigSave,
    handleConfigChange,
    handleEditorValidation,
  } = useNodesSettings(entity, backend);

  return (
    <>
      <Awaiting
        isFetching={isFetching}
        Component={
          <Suspense fallback={<div className="h-[50vh]" />}>
            <div dir="ltr" className="text-left">
              <Editor
                height="50vh"
                className="rounded-sm border"
                defaultLanguage={language}
                defaultValue={config}
                onChange={handleConfigChange}
                onValidate={handleEditorValidation}
              />
            </div>
          </Suspense>
        }
      />
      <Button
        className="w-full"
        variant={!payloadValidity ? "destructive" : "default"}
        onClick={handleConfigSave}
        disabled={!payloadValidity}
      >
        {t("save")}
      </Button>
    </>
  );
};
