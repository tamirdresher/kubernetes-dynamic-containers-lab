FROM kindest/node:v1.37.0@sha256:a1ed56cfb0e7b93589bdf97c8cd566405a265939e3620fc4f5de89adff580ae5
LABEL experiment.owner="dynamic-containers-lab"
COPY binaries/linux/amd64/kubelet /usr/bin/kubelet
COPY binaries/linux/amd64/kubeadm /usr/bin/kubeadm
COPY binaries/linux/amd64/kubectl /usr/bin/kubectl
RUN chmod 0755 /usr/bin/kubelet /usr/bin/kubeadm /usr/bin/kubectl && printf v1.38.0 > /kind/version && kubelet --version && kubeadm version -o short && kubectl version --client -o json
