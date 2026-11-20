# Boiler Decky control-panel presentation

CPU, fan, battery and lighting now use the same 22 px outlined icon treatment and hardware-neutral Boiler panel titles. Decky 3.3.1 reads these titles from titleView. The menu still gets its name from plugin.json, which is also the backend dispatch key. This change keeps existing RPC keys and plugin folders so settings and control calls remain compatible.

Source checks load all four modules against the Decky v2 frontend contract and verify the English and Simplified Chinese titles, icon geometry attributes and unchanged RPC owner. Menu rename, package build and live rendering of the revised assets remain separate acceptance items.
