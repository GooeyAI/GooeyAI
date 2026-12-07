import { useEffect, useRef } from "react";
import { fetchServerAPI } from "~/fetchServerAPI";
import type { CustomComponentProps } from "~/components";
import { useGlobalContext } from "~/globalContext";
import { useAppShellPanelActions } from "~/appShellContext";

declare global {
  interface Window {
    GooeyEmbed?: any;
  }
}

export function GooeyBuilderInlineEmbed(
  props: CustomComponentProps & {
    config: Record<string, any>;
    event_key: string;
    messages?: Record<string, any>[] | null;
    builder_run_url: string;
    workflow_state: Record<string, any>;
    builder_only?: boolean;
  }
) {
  const { config, messages } = props;
  const propsRef = useRef(props);
  propsRef.current = props;

  const controllerRef = useRef<any>(null);

  const ctx = useGlobalContext();
  const { setPanelOpen } = useAppShellPanelActions();

  useEffect(() => {
    const loadEmbed = () => {
      const GooeyEmbed = window.GooeyEmbed;
      if (!GooeyEmbed) return;

      const embedTarget = document.getElementById("gooey-builder-embed");
      if (embedTarget?.children.length) {
        controllerRef.current?.setMessages?.(messages);
        return;
      }

      // builder-only pages are standalone, so there's no sidebar to close
      if (!propsRef.current.builder_only) {
        config.onClose = function () {
          setPanelOpen(propsRef.current.event_key, false);
          window.dispatchEvent(
            new CustomEvent(`${propsRef.current.event_key}:close`)
          );
        };
      }

      async function sendMessage(input_data: any) {
        showSentMessage(input_data);
        let redirectUrl;
        try {
          redirectUrl = await fetchServerAPI<string | null>(
            "/__/gooey-builder/send-message",
            {
              // builder-only pages have no associated workflow to clone
              workflow_url: propsRef.current.builder_only
                ? null
                : window.location.href,
              builder_run_url: propsRef.current.builder_run_url,
              workflow_state: propsRef.current.workflow_state,
              input_data,
            }
          );
        } catch (error) {
          controllerRef.current?.setMessages?.(propsRef.current.messages);
          throw error;
        }
        if (!redirectUrl) return;
        let url = new URL(redirectUrl);
        ctx.current.navigate(url.pathname + url.search);
      }

      // The new run's messages only arrive once the server has cloned the workflow and
      // the page has moved to it, which can take a second or more: show the person's
      // message in the meantime. Edits and reruns replay a turn already on screen.
      function showSentMessage(input_data: any) {
        if (!input_data || input_data.edit_run_url) return;
        const input_prompt = input_data.input_prompt || "";
        const input_images = input_data.input_images || [];
        const input_audio = input_data.input_audio || "";
        const input_documents = input_data.input_documents || [];
        const hasInput =
          input_prompt ||
          input_images.length ||
          input_audio ||
          input_documents.length;
        if (!hasInput) return;
        controllerRef.current?.setMessages?.([
          ...(propsRef.current.messages ?? []),
          {
            role: "user",
            input_prompt,
            input_images,
            input_audio,
            input_documents,
            created_at: new Date().toISOString(),
          },
        ]);
      }

      controllerRef.current = {
        messages,
        onSendMessage: sendMessage,
        onEditQuery: (_messageId: string, input_data: any, webUrl?: string) => {
          // webUrl identifies the run that produced the edited turn, so the
          // server re-runs that turn rather than always the latest one
          if (!webUrl) return;
          sendMessage({ ...input_data, edit_run_url: webUrl });
        },
        // same server path as an edit, minus the prompt: the turn is replayed as-is
        rerun: async (webUrl: string) => {
          if (!webUrl) return;
          sendMessage({ edit_run_url: webUrl });
        },
        onNewConversation: async () => {
          ctx.current.update_session_state({ builderOnNewConversation: true });
        },
      };

      GooeyEmbed.mount(config, controllerRef.current);
    };

    const script = document.getElementById("gooey-embed-script");
    script?.addEventListener("load", loadEmbed);
    loadEmbed();

    // v2 hides the widget's header, so the panel's title button fires this instead. Routed
    // through the controller, the same path the widget's own control uses.
    const newConversationEvent = `${propsRef.current.event_key}:new`;
    const onNewConversation = () =>
      controllerRef.current?.onNewConversation?.();
    const rerunEvent = `${propsRef.current.event_key}:rerun`;
    const onRerun = () =>
      controllerRef.current?.rerun?.(propsRef.current.builder_run_url);
    window.addEventListener(newConversationEvent, onNewConversation);
    window.addEventListener(rerunEvent, onRerun);

    return () => {
      script?.removeEventListener("load", loadEmbed);
      window.removeEventListener(newConversationEvent, onNewConversation);
      window.removeEventListener(rerunEvent, onRerun);
    };
  }, []);

  useEffect(() => {
    controllerRef.current?.setMessages?.(messages);
  }, [messages]);

  return <div id="gooey-builder-embed" />;
}
