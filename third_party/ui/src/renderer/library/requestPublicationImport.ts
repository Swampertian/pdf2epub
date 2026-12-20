import * as path from "node:path";
import { isAcceptedExtension } from "readium-desktop/common/extension";
import { DialogTypeName } from "readium-desktop/common/models/dialog";
import { dialogActions } from "readium-desktop/common/redux/actions";
import { apiDispatch } from "readium-desktop/renderer/common/redux/api/api";
import { getStore } from "./createStore";

export function isPdfPath(file: string): boolean {
    return isAcceptedExtension("pdf", path.extname(file));
}

export function requestPublicationImport(paths: string[]) {
    if (!paths.length) return;
    const { dispatch } = getStore();
    if (paths.some(isPdfPath)) {
        dispatch(dialogActions.openRequest.build(DialogTypeName.PdfImport, { paths }));
    } else {
        apiDispatch(dispatch)()("publication/importFromFs")(paths, false);
    }
}
