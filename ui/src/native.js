// The app window (launcher\AppWindow.cs) can open the Windows file and folder pickers for the page: a page alone is never told
// a file's path. In a browser, or in a window built before it could, canBrowse() is false and paths are typed.
export const canBrowse = () => !!window.comfyPlannerHost?.picker && !!window.chrome?.webview

/** Ask for a path with a native dialog. kind: 'folder' | 'model' (a .gguf file); start: where to open it, if that exists.
 *  Resolves with the path, or '' when the dialog was closed. */
export function browse(kind, start = '') {
  return new Promise((resolve) => {
    const host = window.chrome.webview
    const answer = (e) => {
      const [tag, answered, ...path] = String(e.data).split('|')
      if (tag !== 'picked' || answered !== kind) return
      host.removeEventListener('message', answer)
      resolve(path.join('|'))
    }
    host.addEventListener('message', answer)
    host.postMessage(`pick|${kind}|${start}`)
  })
}
